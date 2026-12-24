"""Paths, settings and small shared helpers."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CLIPMILL_DATA", ROOT / "data")).resolve()
PROJECTS = DATA / "projects"
MODELS = DATA / "models"
UPLOADS = DATA / "uploads"
FONTS = ROOT / "assets" / "fonts"
ASSET_MODELS = ROOT / "assets" / "models"
WEB = ROOT / "web"

SETTINGS_FILE = DATA / "settings.json"
ACCOUNTS_FILE = DATA / "accounts.json"

for _p in (DATA, PROJECTS, MODELS, UPLOADS):
    _p.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    # AI
    "anthropic_api_key": "",
    "claude_model": "claude-sonnet-5-5",
    # optional: send the picker's request through a modelmux gateway instead of straight to Claude
    "modelmux_url": "",              # e.g. http://localhost:8787
    "modelmux_route": "quality",     # a modelmux route name, or "provider/model" to pin one model
    # transcription
    "whisper_model": "small",        # tiny | base | small | medium | large-v3 | large-v3-turbo
    "whisper_device": "auto",        # auto | cpu | cuda
    "language": "",                  # blank = auto-detect
    # clip defaults
    "default_template": "punch",
    "clips_per_video": 5,
    "min_len": 20,
    "max_len": 60,
    # output
    "fps": 30,
    "crf": 20,
    "preset": "medium",
    "loudnorm": True,
    # server
    "port": 8765,
    "instagram_api_version": "v25.0",
    "youtube_privacy": "public",
}

DEFAULT_AUTOPILOT = {
    "enabled": False,
    "watch_dir": str(ROOT / "inbox"),
    "template_id": "punch",
    "clips_per_video": 4,
    "min_len": 20,
    "max_len": 60,
    "platforms": [],                 # youtube | tiktok | instagram
    "require_review": True,
    "posts_per_day": 3,
    "window_start": 9,               # local hour
    "window_end": 21,
    "min_gap_minutes": 120,
}

_lock = threading.RLock()


def _read_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, 0o600)  # holds API keys and account tokens
    os.replace(tmp, path)


def load_settings() -> dict:
    with _lock:
        s = dict(DEFAULT_SETTINGS)
        stored = _read_json(SETTINGS_FILE, {})
        s.update({k: v for k, v in stored.items() if k != "autopilot"})
        ap = dict(DEFAULT_AUTOPILOT)
        ap.update(stored.get("autopilot", {}))
        s["autopilot"] = ap
        if not s.get("anthropic_api_key"):
            s["anthropic_api_key"] = os.environ.get("ANTHROPIC_API_KEY", "")
        return s


def save_settings(patch: dict) -> dict:
    with _lock:
        stored = _read_json(SETTINGS_FILE, {})
        for k, v in patch.items():
            if k == "autopilot":
                ap = stored.get("autopilot", {})
                ap.update(v)
                stored["autopilot"] = ap
            elif k in DEFAULT_SETTINGS:
                stored[k] = v
        _write_json(SETTINGS_FILE, stored)
        return load_settings()


def load_accounts() -> dict:
    with _lock:
        return _read_json(ACCOUNTS_FILE, {})


def save_account(platform: str, data: dict | None, replace: bool = False) -> dict:
    with _lock:
        acc = _read_json(ACCOUNTS_FILE, {})
        if data is None:
            acc.pop(platform, None)
        elif replace:
            acc[platform] = data
        else:
            cur = acc.get(platform, {})
            cur.update(data)
            acc[platform] = cur
        _write_json(ACCOUNTS_FILE, acc)
        return acc.get(platform, {})


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:10]


def now() -> float:
    return time.time()


def project_dir(pid: str) -> Path:
    d = PROJECTS / pid
    d.mkdir(parents=True, exist_ok=True)
    return d
