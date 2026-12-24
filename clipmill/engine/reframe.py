"""Face-tracked 9:16 reframing: finds the speaker and returns a smooth horizontal crop path."""
from __future__ import annotations

import urllib.request
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ..config import ASSET_MODELS, MODELS
from . import media

YUNET_FILE = MODELS / "face_detection_yunet_2023mar.onnx"
YUNET_URLS = [
    "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
]
HAAR_FILE = ASSET_MODELS / "haarcascade_frontalface_default.xml"
SAMPLE_FPS = 5.0


def _ensure_yunet() -> Path | None:
    if YUNET_FILE.exists() and YUNET_FILE.stat().st_size > 100_000:
        return YUNET_FILE
    for url in YUNET_URLS:
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                data = r.read()
            if len(data) > 100_000 and not data.startswith(b"version https://git-lfs"):
                YUNET_FILE.write_bytes(data)
                return YUNET_FILE
        except Exception:
            continue
    return None


class FaceDetector:
    """YuNet (accurate, auto-downloaded once) with a bundled Haar cascade as fallback."""

    def __init__(self):
        self.name = "none"
        self._yunet = None
        self._haar = None
        path = _ensure_yunet()
        if path is not None and hasattr(cv2, "FaceDetectorYN"):
            try:
                self._yunet = cv2.FaceDetectorYN.create(str(path), "", (320, 320), 0.6, 0.3, 50)
                self.name = "yunet"
            except Exception:
                self._yunet = None
        if self._yunet is None and HAAR_FILE.exists() and hasattr(cv2, "CascadeClassifier"):  # gone in OpenCV 5
            c = cv2.CascadeClassifier(str(HAAR_FILE))
            if not c.empty():
                self._haar = c
                self.name = "haar"

    def __call__(self, bgr: np.ndarray) -> list[tuple[float, float, float, float, float]]:
        h, w = bgr.shape[:2]
        if self._yunet is not None:
            self._yunet.setInputSize((w, h))
            _, faces = self._yunet.detect(bgr)
            if faces is None:
                return []
            return [(float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])) for f in faces]
        if self._haar is not None:
            gray = cv2.equalizeHist(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
            found = self._haar.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6,
                                                minSize=(max(24, w // 30), max(24, w // 30)))
            return [(float(x), float(y), float(fw), float(fh), 0.8) for (x, y, fw, fh) in found]
        return []


_detector: FaceDetector | None = None


def detector() -> FaceDetector:
    global _detector
    if _detector is None:
        _detector = FaceDetector()
    return _detector


def _hist(frame: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    hst = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    return cv2.normalize(hst, hst).flatten()


def _smooth_shot(xs: list[float]) -> list[float]:
    a = np.array(xs, dtype=float)
    if len(a) >= 5:
        pad = np.pad(a, 2, mode="edge")
        a = np.array([np.median(pad[i:i + 5]) for i in range(len(xs))])
    if a.max() - a.min() < 0.06:          # speaker barely moves: lock the camera
        return [float(np.median(a))] * len(a)
    alpha = 0.3                            # zero-phase exponential smoothing
    f = a.copy()
    for i in range(1, len(f)):
        f[i] = alpha * a[i] + (1 - alpha) * f[i - 1]
    b = f.copy()
    for i in range(len(b) - 2, -1, -1):
        b[i] = alpha * f[i] + (1 - alpha) * b[i + 1]
    return b.tolist()


def track(src: str | Path, start: float, end: float,
          progress: Callable[[float, str], None] | None = None) -> dict:
    """Returns {path: [[t_rel, cx]], cuts: [t_rel], face_ratio, detector}. cx is 0..1 of source width."""
    det = detector()
    samples: list[tuple[float, list]] = []
    cut_idx = [0]
    prev = None
    total = max(end - start, 0.1)
    for t, frame in media.frames(src, start, end, SAMPLE_FPS, 640):
        h, w = frame.shape[:2]
        faces = det(np.ascontiguousarray(frame[:, :, ::-1])) if det.name != "none" else []
        norm = [((x + fw / 2) / w, (y + fh / 2) / h, fw / w, fh / h, s) for x, y, fw, fh, s in faces]
        hst = _hist(frame)
        if prev is not None and cv2.compareHist(prev, hst, cv2.HISTCMP_CORREL) < 0.55:
            cut_idx.append(len(samples))
        prev = hst
        samples.append((t, norm))
        if progress and len(samples) % 10 == 0:
            progress(min(0.99, t / total), "Tracking the speaker")
    if not samples:
        return {"path": [[0.0, 0.5]], "cuts": [], "face_ratio": 0.0, "detector": det.name}

    xs: list[float | None] = [None] * len(samples)
    bounds = cut_idx + [len(samples)]
    for a, b in zip(bounds[:-1], bounds[1:]):
        chosen = None
        for k in range(a, b):
            faces = samples[k][1]
            if not faces:
                continue
            area = lambda f: f[2] * f[3]
            big = max(faces, key=area)
            if chosen is None:
                pick = big
            else:
                near = min(faces, key=lambda f: abs(f[0] - chosen))
                pick = near if abs(near[0] - chosen) < 0.12 and area(near) >= 0.5 * area(big) else big
            xs[k] = pick[0]
            chosen = pick[0]
        seg = xs[a:b]
        known = [i for i, v in enumerate(seg) if v is not None]
        if not known:
            filled = [0.5] * (b - a)
        else:
            filled, last = [], seg[known[0]]
            for v in seg:
                last = v if v is not None else last
                filled.append(last)
        xs[a:b] = _smooth_shot(filled)

    face_ratio = sum(1 for _, f in samples if f) / len(samples)
    path = [[round(samples[i][0], 2), round(float(xs[i]), 4)] for i in range(len(samples))]
    # drop redundant points (same x) to keep the stored path small
    slim = [path[0]]
    for i in range(1, len(path)):
        if i == len(path) - 1 or abs(path[i][1] - slim[-1][1]) > 0.002 or i in cut_idx or (i + 1) in cut_idx:
            slim.append(path[i])
    return {"path": slim, "cuts": [round(samples[i][0], 2) for i in cut_idx[1:]],
            "face_ratio": round(face_ratio, 3), "detector": det.name}


def x_at(path: list[list[float]], t: float, cuts: list[float] | None = None) -> float:
    """Center x (0..1) at time t. Jumps instead of gliding across scene cuts."""
    if not path:
        return 0.5
    if t <= path[0][0]:
        return path[0][1]
    for (t0, x0), (t1, x1) in zip(path[:-1], path[1:]):
        if t0 <= t <= t1:
            if cuts and any(t0 < c <= t1 for c in cuts):
                return x0 if t < next(c for c in cuts if t0 < c <= t1) else x1
            return x0 + (x1 - x0) * ((t - t0) / (t1 - t0) if t1 > t0 else 0)
    return path[-1][1]
