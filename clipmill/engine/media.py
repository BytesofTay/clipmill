"""ffmpeg / ffprobe helpers."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

ProgressCb = Callable[[float, str], None] | None


class MediaError(RuntimeError):
    pass


_FFMPEG: str | None = None


def ffmpeg_bin() -> str:
    """The ffmpeg to run. Captions need the `ass` filter (libass), which some builds leave out
    (Homebrew's default ffmpeg since 8.x), so fall back to the copy bundled with imageio-ffmpeg."""
    global _FFMPEG
    if _FFMPEG is None:
        choice = shutil.which("ffmpeg") or "ffmpeg"
        try:
            listing = subprocess.run([choice, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
            has_ass = any(line.split()[1:2] == ["ass"] for line in listing.splitlines())
        except OSError:
            has_ass = False
        if not has_ass:
            try:
                import imageio_ffmpeg

                choice = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                pass
        _FFMPEG = choice
    return _FFMPEG


def require_ffmpeg() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise MediaError(f"{tool} was not found on PATH. Install ffmpeg and restart Clipmill.")


def probe(path: str | Path) -> dict:
    cmd = ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    except subprocess.CalledProcessError as e:
        raise MediaError(f"Could not read video: {e.stderr.strip()[:300]}") from e
    info = json.loads(out)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None:
        raise MediaError("The file has no video stream.")
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int(v.get("tags", {}).get("rotate", rot) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    fps = 30.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        num, _, den = (v.get(key) or "0/1").partition("/")
        try:
            val = float(num) / float(den or 1)
            if 1 < val < 241:
                fps = val
                break
        except (ValueError, ZeroDivisionError):
            pass
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    return {"duration": dur, "width": w, "height": h, "fps": round(fps, 3),
            "has_audio": a is not None, "vcodec": v.get("codec_name")}


def run_ffmpeg(args: list[str], duration: float | None = None, progress: ProgressCb = None,
               label: str = "", cwd: str | Path | None = None) -> None:
    """Run ffmpeg, reporting 0..1 progress from -progress output."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", cwd=str(cwd) if cwd else None, bufsize=1)
    err_tail: list[str] = []

    def _drain_err():
        for line in proc.stderr:  # type: ignore[union-attr]
            err_tail.append(line.rstrip())
            if len(err_tail) > 40:
                err_tail.pop(0)

    import threading
    t = threading.Thread(target=_drain_err, daemon=True)
    t.start()
    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            if progress and duration and line.startswith("out_time_us="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                progress(min(1.0, max(0.0, us / 1e6 / duration)), label)
    except BaseException:
        proc.kill()  # cancelled (project deleted) or interrupted: don't leave ffmpeg running
        proc.wait()
        raise
    proc.wait()
    t.join(timeout=2)
    if proc.returncode != 0:
        msg = "\n".join(l for l in err_tail if l and not l.startswith("  "))[-800:]
        raise MediaError(f"ffmpeg failed ({proc.returncode}): {msg}")


def extract_audio(src: str | Path, dst: str | Path, duration: float | None = None,
                  progress: ProgressCb = None) -> None:
    run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
               duration, progress, "Extracting audio")


def lead_in(src: str | Path, start: float) -> float:
    """Seconds from the last video frame at or before `start` up to `start` (0 when frames are dense).

    Screen recordings only store a frame when the picture changes, so a cut can land seconds after
    the frame that is on screen. Seeking that much earlier lets ffmpeg hold the right picture from
    the first instant of the clip instead of starting late."""
    if start <= 0:
        return 0.0
    lo = max(0.0, start - 60.0)
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals",
           f"{lo:.3f}%{start + 0.05:.3f}", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(src)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    before = []
    for line in out.splitlines():
        try:
            t = float(line.strip().strip(","))
        except ValueError:
            continue
        if t <= start + 0.001:
            before.append(t)
    if not before:
        return 0.0
    gap = start - max(before)
    return round(min(start, gap + 0.05), 3) if gap > 0.1 else 0.0


def make_proxy(src: str | Path, dst: str | Path, start: float, end: float, progress: ProgressCb = None) -> None:
    """Small H.264 copy of a window of the source for the browser editor."""
    pad = lead_in(src, start)
    vf, af = "scale=-2:'min(720,ih)'", []
    if pad:
        vf = f"fps=30:start_time=0,trim=start={pad:.3f},setpts=PTS-STARTPTS," + vf
        af = ["-af", f"atrim=start={pad:.3f},asetpts=PTS-STARTPTS"]
    run_ffmpeg(["-ss", f"{start - pad:.3f}", "-t", f"{end - start + pad:.3f}", "-i", str(src),
                "-vf", vf, *af, "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "27", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                "-ac", "2", "-t", f"{end - start:.3f}", "-movflags", "+faststart", str(dst)],
               end - start, progress, "Making the editor preview")


def thumbnail(video: str | Path, dst: str | Path, t: float) -> None:
    run_ffmpeg(["-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
                "-vf", "scale=360:-2", "-q:v", "4", str(dst)])


def audio_energy(wav: str | Path, hop: float = 0.5) -> np.ndarray:
    """RMS loudness per `hop` seconds from a 16 kHz mono wav, scaled 0..1."""
    import wave

    with wave.open(str(wav), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        step = int(sr * hop)
        out = []
        while True:
            frames = w.readframes(step * 20)
            if not frames:
                break
            x = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            usable = len(x) // step * step
            if usable:
                out.extend(np.sqrt(np.mean(x[:usable].reshape(-1, step) ** 2, axis=1)).tolist())
        if not out or n == 0:
            return np.zeros(1)
    e = np.array(out)
    lo, hi = np.percentile(e, 5), np.percentile(e, 98)
    return np.clip((e - lo) / max(hi - lo, 1e-6), 0, 1)


def frames(src: str | Path, start: float, end: float, fps: float = 5.0, width: int = 640):
    """Yield (t_rel, rgb_frame) sampled from [start, end] using ffmpeg."""
    info = probe(src)
    w = min(width, info["width"]) // 2 * 2
    h = int(round(info["height"] * w / info["width"])) // 2 * 2
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}",
           "-t", f"{end - start:.3f}", "-i", str(src), "-vf", f"fps={fps},scale={w}:{h}",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = w * h * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)  # type: ignore[union-attr]
            if len(buf) < size:
                break
            yield i / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        proc.kill()
        proc.wait()
