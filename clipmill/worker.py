"""Background jobs: process a long video into clips, render clips, publish posts."""
from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import db
from .config import UPLOADS, load_accounts, load_settings, new_id, now, project_dir
from .engine import highlights, media, reframe, render, styles
from .engine import transcribe as stt

WINDOW_PAD = 30.0
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


class Cancelled(Exception):
    pass


def enqueue(kind: str, ref: str) -> None:
    if db.one("SELECT id FROM jobs WHERE kind=? AND ref=? AND status='queued'", (kind, ref)):
        return
    db.execute("INSERT INTO jobs(kind, ref, status, progress, created_at) VALUES(?,?,?,?,?)",
               (kind, ref, "queued", 0, now()))


# ------------------------------------------------------------------ project pipeline

def _project_progress(pid: str, stage: str, value: float) -> None:
    if db.get("projects", pid) is None:
        raise Cancelled()
    db.update("projects", pid, {"stage": stage, "progress": round(value, 4), "status": "processing"})


def _download(pid: str, url: str, pdir: Path) -> Path:
    import yt_dlp

    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = (d.get("downloaded_bytes", 0) / total) if total else 0
            _project_progress(pid, "Downloading", 0.1 * frac)

    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
            "merge_output_format": "mp4", "outtmpl": str(pdir / "source.%(ext)s"), "noplaylist": True,
            "progress_hooks": [hook], "quiet": True, "no_warnings": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info.get("title"):
            db.update("projects", pid, {"name": info["title"][:120]})
    files = [p for p in pdir.glob("source.*") if p.suffix.lower() in VIDEO_EXT]
    if not files:
        raise RuntimeError("Download finished but no video file was found.")
    return files[0]


def process_project(job: dict) -> None:
    pid = job["ref"]
    p = db.get("projects", pid)
    if p is None:
        return
    opts = p.get("options") or {}
    settings = load_settings()
    pdir = project_dir(pid)
    media.require_ffmpeg()

    src = Path(p["source_path"]) if p.get("source_path") else None
    if src is None or not src.exists():
        if not p.get("source_url"):
            raise RuntimeError("The source video is missing.")
        _project_progress(pid, "Downloading", 0.0)
        src = _download(pid, p["source_url"], pdir)
        db.update("projects", pid, {"source_path": str(src)})
    meta = media.probe(src)
    db.update("projects", pid, {"duration": meta["duration"], "width": meta["width"],
                                "height": meta["height"], "fps": meta["fps"]})
    if not meta["has_audio"]:
        raise RuntimeError("This video has no audio track, so there is nothing to transcribe.")

    wav = pdir / "audio.wav"
    if not wav.exists():
        media.extract_audio(src, wav, meta["duration"],
                            lambda f, _: _project_progress(pid, "Extracting audio", 0.10 + 0.02 * f))

    tpath = pdir / "transcript.json"
    if tpath.exists():
        transcript = json.loads(tpath.read_text(encoding="utf-8"))
    else:
        transcript = stt.transcribe(str(wav), settings["whisper_model"], settings["whisper_device"],
                                    settings.get("language", ""),
                                    lambda f, msg: _project_progress(pid, msg, 0.12 + 0.48 * f))
        tpath.write_text(json.dumps(transcript), encoding="utf-8")
    db.update("projects", pid, {"language": transcript.get("language", "")})

    _project_progress(pid, "Finding the best moments", 0.6)
    energy = media.audio_energy(wav)
    n = int(opts.get("clips") or settings["clips_per_video"])
    min_len = int(opts.get("min_len") or settings["min_len"])
    max_len = int(opts.get("max_len") or settings["max_len"])
    picker: dict = {}
    picks, method = highlights.pick_clips(transcript, n, min_len, max_len, settings, energy,
                                          lambda f, msg: _project_progress(pid, msg, 0.6 + 0.05 * f), picker)
    if not picks:
        raise RuntimeError("No usable speech was found to make clips from.")
    db.update("projects", pid, {"options": {**opts, "method": method, "picker": picker if method == "modelmux" else None}})

    words = stt.flat_words(transcript)
    tid = opts.get("template_id") or settings["default_template"]
    style = styles.get_template(tid)
    db.execute("DELETE FROM clips WHERE project_id=?", (pid,))
    ids = []
    for i, c in enumerate(picks):
        cid = new_id("c")
        ws, we = max(0.0, c["start"] - WINDOW_PAD), min(meta["duration"], c["end"] + WINDOW_PAD)
        db.insert("clips", {
            "id": cid, "project_id": pid, "idx": i, "start": c["start"], "end": c["end"],
            "title": c["title"], "hook": c["hook"], "caption": c["caption"], "hashtags": c["hashtags"],
            "score": c["score"], "reason": c["reason"],
            "words": highlights.clip_words(words, ws, we, c.get("emphasis")),
            "style": style, "template_id": tid, "framing": {"mode": style["framing"]["mode"], "track": True, "x": 0.5},
            "status": "queued", "preview_start": ws, "preview_end": we, "created_at": now(), "updated_at": now()})
        ids.append(cid)

    for i, cid in enumerate(ids):
        base, span = 0.65 + 0.35 * i / len(ids), 0.35 / len(ids)
        prog = lambda f, msg, b=base, s=span, k=i: _project_progress(pid, f"Clip {k + 1}/{len(ids)}: {msg}", b + s * f)
        prepare_clip(cid, src, meta, lambda f, msg: prog(0.5 * f, msg))
        try:
            render_clip_now(cid, lambda f, msg: prog(0.5 + 0.5 * f, msg))
        except Cancelled:
            raise
        except Exception as e:  # one bad clip should not sink the project
            traceback.print_exc()
            db.update("clips", cid, {"status": "error", "error": str(e)[:500]})
    db.update("projects", pid, {"status": "done", "stage": "Done", "progress": 1.0, "error": None})

    platforms = opts.get("platforms") or []
    if platforms:
        from .scheduler import queue_project_posts
        queue_project_posts(pid, platforms, review=bool(opts.get("review", True)))


def prepare_clip(cid: str, src: Path, meta: dict, progress=None) -> None:
    """Speaker tracking over the clip window + a small proxy video for the editor."""
    c = db.get("clips", cid)
    pdir = project_dir(c["project_id"])
    ws, we = c["preview_start"], c["preview_end"]
    framing = dict(c.get("framing") or {})
    if progress:
        progress(0.0, "Tracking the speaker")
    tk = reframe.track(src, ws, we, (lambda f, msg: progress(0.7 * f, msg)) if progress else None)
    framing.update({"path": [[round(t + ws, 2), x] for t, x in tk["path"]],
                    "cuts": [round(t + ws, 2) for t in tk["cuts"]],
                    "face_ratio": tk["face_ratio"], "detector": tk["detector"]})
    if framing.get("mode") == "auto":
        framing["mode"] = "fill" if tk["face_ratio"] >= 0.3 else "fit"
    if progress:
        progress(0.75, "Making the editor preview")
    proxy = pdir / f"{cid}_proxy.mp4"
    media.make_proxy(src, proxy, ws, we, (lambda f, msg: progress(0.75 + 0.25 * f, msg)) if progress else None)
    db.update("clips", cid, {"framing": framing, "preview": proxy.name})


def render_clip_now(cid: str, progress=None) -> None:
    c = db.get("clips", cid)
    if c is None:
        raise Cancelled()
    p = db.get("projects", c["project_id"])
    if p is None:
        raise Cancelled()
    settings = load_settings()
    src = Path(p["source_path"])
    meta = media.probe(src)
    style = styles.normalize_style(c.get("style"))
    # base name only: a logo path must never reach outside the uploads folder
    logo = UPLOADS / Path(str(style["brand"]["logo"])).name if style["brand"].get("logo") else None
    pdir = project_dir(p["id"])
    outdir = pdir / "clips"
    outdir.mkdir(exist_ok=True)
    stamp = int(time.time())
    out = outdir / f"{cid}_{stamp}.mp4"
    snapshot = _edit_state(c)
    db.update("clips", cid, {"status": "rendering", "progress": 0, "error": None})

    def cb(f, msg):
        if db.get("clips", cid) is None:
            raise Cancelled()
        db.update("clips", cid, {"progress": round(f, 3)})
        if progress:
            progress(f, msg)

    render.render_clip(src, out, float(c["start"]), float(c["end"]), c.get("words") or [], style,
                       c.get("hook") or "", c.get("framing") or {}, meta, settings, pdir / "work" / cid,
                       logo, cb)
    thumb = outdir / f"{cid}_{stamp}.jpg"
    media.thumbnail(out, thumb, min(1.2, (c["end"] - c["start"]) / 2))
    for old in (c.get("output"), c.get("thumb")):
        if old and (outdir / old).exists() and old not in (out.name, thumb.name):
            (outdir / old).unlink(missing_ok=True)
    shutil.rmtree(pdir / "work" / cid, ignore_errors=True)
    latest = db.get("clips", cid)
    changed = latest is not None and _edit_state(latest) != snapshot  # edited while rendering
    db.update("clips", cid, {"status": "edited" if changed else "ready", "progress": 1, "output": out.name,
                             "thumb": thumb.name, "rendered_at": now()})


def _edit_state(c: dict) -> str:
    return json.dumps([c.get(k) for k in ("start", "end", "words", "style", "hook", "framing")], sort_keys=True)


def render_clip(job: dict) -> None:
    render_clip_now(job["ref"])


# ------------------------------------------------------------------ publishing

def publish_post(job: dict) -> None:
    from .publish import instagram, tiktok, youtube

    post = db.get("posts", job["ref"])
    if post is None or post["status"] == "cancelled":
        return
    clip = db.get("clips", post["clip_id"])
    if clip is None:
        raise RuntimeError("The clip was deleted.")
    if clip["status"] != "ready" or not clip.get("output"):
        raise RuntimeError("The clip has no finished render yet.")
    path = project_dir(clip["project_id"]) / "clips" / clip["output"]
    mod = {"youtube": youtube, "tiktok": tiktok, "instagram": instagram}[post["platform"]]
    acc = load_accounts().get(post["platform"], {})
    db.update("posts", post["id"], {"status": "uploading", "error": None})

    def cb(f, msg):
        db.update("posts", post["id"], {"status": "uploading" if f < 0.85 else "processing"})

    import requests

    try:
        res = mod.publish(acc, path, post, cb)
    except requests.RequestException as e:
        host = getattr(getattr(e, "request", None), "url", "") or ""
        raise RuntimeError(f"Couldn't reach {post['platform']} ({type(e).__name__}). Check your internet connection"
                           f"{' and that ' + host.split('/')[2] + ' is reachable' if host.count('/') >= 2 else ''}.") from None
    opts = post.get("options") or {}
    if res.get("note"):
        opts["note"] = res["note"]
    db.update("posts", post["id"], {"status": res.get("status", "published"), "remote_id": res.get("remote_id"),
                                    "url": res.get("url"), "options": opts})


# ------------------------------------------------------------------ runner

HANDLERS = {"process_project": process_project, "render_clip": render_clip, "publish_post": publish_post}


def _on_error(job: dict, err: Exception) -> None:
    msg = str(err)[:800] or type(err).__name__
    if job["kind"] == "process_project" and db.get("projects", job["ref"]):
        db.update("projects", job["ref"], {"status": "error", "error": msg})
    elif job["kind"] == "render_clip" and db.get("clips", job["ref"]):
        db.update("clips", job["ref"], {"status": "error", "error": msg})
    elif job["kind"] == "publish_post" and db.get("posts", job["ref"]):
        db.update("posts", job["ref"], {"status": "error", "error": msg})


class Worker:
    LANES = {"process": ("process_project", "render_clip"), "publish": ("publish_post",)}

    def __init__(self):
        self._stop = threading.Event()

    def start(self) -> None:
        db.execute("UPDATE jobs SET status='queued' WHERE status='running'")
        db.execute("UPDATE projects SET status='queued' WHERE status='processing'")
        db.execute("UPDATE clips SET status='queued' WHERE status='rendering'")
        db.execute("UPDATE posts SET status='queued' WHERE status IN ('uploading','processing')")
        for lane in self.LANES:
            threading.Thread(target=self._loop, args=(lane,), daemon=True, name=f"clipmill-{lane}").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self, lane: str) -> None:
        kinds = self.LANES[lane]
        marks = ",".join("?" * len(kinds))
        while not self._stop.is_set():
            job = db.one(f"SELECT * FROM jobs WHERE status='queued' AND kind IN ({marks}) ORDER BY id LIMIT 1", kinds)
            if job is None:
                time.sleep(1.0)
                continue
            db.execute("UPDATE jobs SET status='running', started_at=? WHERE id=?", (now(), job["id"]))
            try:
                HANDLERS[job["kind"]](job)
                db.execute("UPDATE jobs SET status='done', progress=1, finished_at=? WHERE id=?", (now(), job["id"]))
            except Cancelled:
                db.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?", (now(), job["id"]))
            except Exception as e:
                table = {"process_project": "projects", "render_clip": "clips", "publish_post": "posts"}[job["kind"]]
                if db.get(table, job["ref"]) is None:  # deleted while running
                    db.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?", (now(), job["id"]))
                    continue
                traceback.print_exc()
                db.execute("UPDATE jobs SET status='error', error=?, finished_at=? WHERE id=?",
                           (str(e)[:1000], now(), job["id"]))
                _on_error(job, e)
