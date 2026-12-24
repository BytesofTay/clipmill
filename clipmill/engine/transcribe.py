"""Speech-to-text with word timestamps (faster-whisper)."""
from __future__ import annotations

import threading
from typing import Callable

from ..config import MODELS

_models: dict = {}
_lock = threading.Lock()


def _device(pref: str) -> tuple[str, str]:
    if pref == "cpu":
        return "cpu", "int8"
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    if pref == "cuda":
        raise RuntimeError("CUDA was requested but no GPU is available to faster-whisper.")
    return "cpu", "int8"


def load_model(size: str, pref: str = "auto"):
    from faster_whisper import WhisperModel

    device, compute = _device(pref)
    key = (size, device, compute)
    with _lock:
        if key not in _models:
            _models.clear()  # keep one model in memory
            _models[key] = WhisperModel(size, device=device, compute_type=compute,
                                        download_root=str(MODELS / "whisper"))
        return _models[key]


def _load_audio(path: str):
    """16 kHz mono wav -> float32 samples. Reading it here avoids faster-whisper's own decoder,
    which breaks on newer PyAV releases; anything else is passed through as a path."""
    import wave

    import numpy as np

    try:
        with wave.open(path, "rb") as w:
            if w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2:
                return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except (wave.Error, OSError):
        pass
    return path


def transcribe(audio_path: str, size: str = "small", device: str = "auto", language: str = "",
               progress: Callable[[float, str], None] | None = None) -> dict:
    """Returns {language, duration, segments:[{s,e,text,words:[{w,s,e,p}]}]}."""
    if progress:
        progress(0.0, f"Loading Whisper '{size}' model (first run downloads it)")
    try:
        model = load_model(size, device)
    except Exception as e:
        raise RuntimeError(f"Couldn't load the Whisper '{size}' speech model ({type(e).__name__}: {str(e)[:160]}). "
                           "It downloads once from huggingface.co on first use, so check your internet connection, "
                           "or pick a smaller model in Settings.") from e
    segments, info = model.transcribe(
        _load_audio(audio_path),
        language=language or None,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=5,
        condition_on_previous_text=False,
    )
    out = []
    total = float(info.duration or 0) or 1.0
    for seg in segments:
        words = []
        for w in seg.words or []:
            text = w.word.strip()
            if not text:
                continue
            words.append({"w": text, "s": round(float(w.start), 3), "e": round(float(w.end), 3),
                          "p": round(float(w.probability), 3)})
        if words:
            out.append({"s": words[0]["s"], "e": words[-1]["e"], "text": seg.text.strip(),
                        "words": words})
        if progress:
            progress(min(0.999, seg.end / total), "Transcribing")
    return {"language": info.language, "duration": total, "segments": out}


def flat_words(transcript: dict) -> list[dict]:
    return [w for seg in transcript.get("segments", []) for w in seg["words"]]
