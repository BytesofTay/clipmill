"""Posting queue: builds posts from clips, finds open slots, dispatches due posts, watches the inbox folder."""
from __future__ import annotations

import shutil
import threading
import time
import traceback
from pathlib import Path

from . import db
from .config import load_settings, new_id, now, project_dir
from .worker import VIDEO_EXT, enqueue

PLATFORMS = ("youtube", "tiktok", "instagram")
ACTIVE = ("review", "scheduled", "queued", "uploading", "processing", "published", "sent_to_inbox")


def post_defaults(clip: dict, platform: str) -> dict:
    tags = clip.get("hashtags") or []
    tag_line = " ".join("#" + t for t in tags)
    caption = (clip.get("caption") or clip.get("title") or "").strip()
    desc = (caption + ("\n\n" + tag_line if tag_line else "")).strip()
    return {"title": (clip.get("title") or caption)[:100], "description": desc,
            "options": {"hashtags": tags}}


def _day_bounds(t: float, hour: int) -> float:
    lt = time.localtime(t)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, 0, 0, 0, 0, -1))


def next_slot(platform: str, taken: list[float] | None = None) -> float:
    ap = load_settings()["autopilot"]
    per_day = max(1, int(ap.get("posts_per_day", 3)))
    ws, we = int(ap.get("window_start", 9)), int(ap.get("window_end", 21))
    if we <= ws:
        ws, we = 0, 24
    gap = max(0, int(ap.get("min_gap_minutes", 120))) * 60
    rows = db.q(f"SELECT scheduled_at FROM posts WHERE platform=? AND scheduled_at IS NOT NULL "
                f"AND status IN ({','.join('?' * len(ACTIVE))})", (platform, *ACTIVE))
    existing = [r["scheduled_at"] for r in rows] + list(taken or [])
    t = now() + 120
    for _ in range(5000):
        start = _day_bounds(t, ws)
        end = start + (we - ws) * 3600
        if t < start:
            t = start
            continue
        if t >= end:
            t = _day_bounds(start + 86400 + 3600, ws)
            continue
        day0 = _day_bounds(t, 0)
        if sum(1 for x in existing if day0 <= x < day0 + 86400) >= per_day:
            t = _day_bounds(start + 86400 + 3600, ws)
            continue
        clash = [x for x in existing if abs(x - t) < gap]
        if clash:
            t = max(clash) + gap
            continue
        return t
    return t


def create_post(clip: dict, platform: str, when: str | float = "now", overrides: dict | None = None,
                taken: list[float] | None = None) -> dict:
    d = post_defaults(clip, platform)
    ov = overrides or {}
    for k in ("title", "description"):
        if ov.get(k):
            d[k] = ov[k]
    d["options"].update(ov.get("options") or {})
    pid = new_id("p")
    status, at = "queued", now()
    if when == "review":
        status, at = "review", None
    elif when == "slot":
        status, at = "scheduled", next_slot(platform, taken)
    elif isinstance(when, (int, float)):
        status, at = ("scheduled", float(when)) if float(when) > now() + 30 else ("queued", now())
    db.insert("posts", {"id": pid, "clip_id": clip["id"], "platform": platform, "status": status,
                        "scheduled_at": at, "title": d["title"], "description": d["description"],
                        "options": d["options"], "created_at": now(), "updated_at": now()})
    if status == "queued":
        enqueue("publish_post", pid)
    return db.get("posts", pid)


def queue_project_posts(project_id: str, platforms: list[str], review: bool = True) -> None:
    clips = db.q("SELECT * FROM clips WHERE project_id=? AND status='ready' ORDER BY score DESC", (project_id,))
    taken: dict[str, list[float]] = {p: [] for p in platforms}
    for c in clips:
        for p in platforms:
            if p not in PLATFORMS:
                continue
            post = create_post(c, p, "review" if review else "slot", taken=taken[p])
            if post.get("scheduled_at"):
                taken[p].append(post["scheduled_at"])


def approve(post_id: str) -> dict:
    post = db.get("posts", post_id)
    if post and post["status"] == "review":
        db.update("posts", post_id, {"status": "scheduled", "scheduled_at": next_slot(post["platform"])})
    return db.get("posts", post_id)


def dispatch_due() -> None:
    for post in db.q("SELECT id FROM posts WHERE status='scheduled' AND scheduled_at<=?", (now(),)):
        db.update("posts", post["id"], {"status": "queued"})
        enqueue("publish_post", post["id"])


class Autopilot:
    """Watches a folder for new videos and turns each into a project; also releases scheduled posts."""

    def __init__(self):
        self._sizes: dict[str, tuple[int, float]] = {}
        self.last_scan = 0.0
        self.last_error = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="clipmill-autopilot").start()

    def _loop(self) -> None:
        while True:
            try:
                dispatch_due()
                ap = load_settings()["autopilot"]
                if ap.get("enabled"):
                    self.scan(ap)
                self.last_error = ""
            except Exception as e:
                self.last_error = str(e)[:300]
                traceback.print_exc()
            time.sleep(10)

    def scan(self, ap: dict) -> None:
        folder = Path(ap.get("watch_dir") or "").expanduser()
        if not str(folder).strip():
            return
        folder.mkdir(parents=True, exist_ok=True)
        self.last_scan = now()
        for f in sorted(folder.iterdir()):
            if not f.is_file() or f.suffix.lower() not in VIDEO_EXT or f.name.startswith("."):
                continue
            key = str(f.resolve())
            st = f.stat()
            if db.one("SELECT path FROM seen_files WHERE path=? AND size=? AND mtime=?", (key, st.st_size, st.st_mtime)):
                continue
            prev = self._sizes.get(key)
            self._sizes[key] = (st.st_size, now())
            if prev is None or prev[0] != st.st_size or now() - prev[1] < 8:
                continue  # still copying, look again next scan
            self._import(f, st, ap)
            self._sizes.pop(key, None)

    def _import(self, f: Path, st, ap: dict) -> None:
        pid = new_id("v")
        pdir = project_dir(pid)
        dest = pdir / ("source" + f.suffix.lower())
        done_dir = f.parent / "done"
        done_dir.mkdir(exist_ok=True)
        shutil.copy2(f, dest)
        db.insert("projects", {
            "id": pid, "name": f.stem[:120], "source_path": str(dest), "status": "queued", "stage": "Queued",
            "progress": 0, "options": {"template_id": ap.get("template_id"), "clips": ap.get("clips_per_video"),
                                       "min_len": ap.get("min_len"), "max_len": ap.get("max_len"),
                                       "platforms": ap.get("platforms") or [],
                                       "review": bool(ap.get("require_review", True)), "origin": "autopilot"},
            "created_at": now(), "updated_at": now()})
        db.execute("INSERT OR REPLACE INTO seen_files(path, size, mtime, project_id, created_at) VALUES(?,?,?,?,?)",
                   (str(f.resolve()), st.st_size, st.st_mtime, pid, now()))
        try:
            shutil.move(str(f), str(done_dir / f.name))
        except OSError:
            pass
        enqueue("process_project", pid)
