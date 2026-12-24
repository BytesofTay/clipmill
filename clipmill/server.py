"""HTTP API + web UI."""
from __future__ import annotations

import os
import re
import secrets
from urllib.parse import quote, urlsplit
import shutil
import time
from pathlib import Path

from contextlib import asynccontextmanager

import requests
from fastapi.concurrency import run_in_threadpool
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config, db, scheduler
from .config import (FONTS, PROJECTS, UPLOADS, WEB, load_accounts, load_settings, new_id, now,
                     project_dir, save_account, save_settings)
from .engine import styles
from .publish import instagram, tiktok, youtube
from .worker import VIDEO_EXT, Worker, enqueue

worker = Worker()
autopilot = scheduler.Autopilot()


@asynccontextmanager
async def lifespan(_app):
    styles.ensure_builtin_templates()
    worker.start()
    autopilot.start()
    yield
    worker.stop()


class SameOriginOnly:
    """Refuse changes sent by other websites. There is no login, so without this any page open in the
    browser could create projects or publish posts by submitting a form to localhost."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            origin = h.get("origin")
            foreign = h.get("sec-fetch-site") in ("cross-site", "same-site")
            if origin is not None:
                foreign = foreign or urlsplit(origin).netloc.lower() != h.get("host", "").lower()
            if foreign:
                await JSONResponse({"detail": "Blocked: this request came from another website."},
                                   status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = FastAPI(title="Clipmill", docs_url="/api/docs", lifespan=lifespan)
app.add_middleware(SameOriginOnly)
# Checking the Host header stops DNS rebinding. run.py --allow-host adds names for use on a network.
app.add_middleware(TrustedHostMiddleware, www_redirect=False, allowed_hosts=[
    "localhost", "127.0.0.1", *filter(None, os.environ.get("CLIPMILL_ALLOWED_HOSTS", "").split(","))])
_oauth_state: dict[str, dict] = {}
OAUTH = {"youtube": youtube, "tiktok": tiktok}
SECRET_KEYS = {"client_secret", "access_token", "refresh_token", "user_token", "page_token", "app_secret"}


app.mount("/static", StaticFiles(directory=WEB), name="static")
app.mount("/fonts", StaticFiles(directory=FONTS), name="fonts")
app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")
app.mount("/media", StaticFiles(directory=PROJECTS), name="media")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((WEB / "index.html").read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ helpers

def _clip_out(c: dict, full: bool = False) -> dict:
    base = f"/media/{c['project_id']}"
    out = {k: c.get(k) for k in ("id", "project_id", "idx", "start", "end", "title", "hook", "caption",
                                 "hashtags", "score", "reason", "status", "error", "progress", "template_id",
                                 "rendered_at", "updated_at", "preview_start", "preview_end")}
    out["duration"] = round(c["end"] - c["start"], 2)
    out["thumb_url"] = f"{base}/clips/{c['thumb']}" if c.get("thumb") else None
    out["video_url"] = f"{base}/clips/{c['output']}" if c.get("output") else None
    out["preview_url"] = f"{base}/{c['preview']}" if c.get("preview") else None
    fr = c.get("framing") or {}
    out["framing_mode"] = fr.get("mode")
    if full:
        out.update({"words": c.get("words") or [], "style": styles.normalize_style(c.get("style")),
                    "framing": fr})
        out["posts"] = [_post_out(p) for p in db.q("SELECT * FROM posts WHERE clip_id=? ORDER BY created_at DESC",
                                                   (c["id"],))]
    return out


def _post_out(p: dict) -> dict:
    return {k: p.get(k) for k in ("id", "clip_id", "platform", "status", "scheduled_at", "title", "description",
                                  "options", "remote_id", "url", "error", "created_at", "updated_at")}


def _project_out(p: dict, with_clips: bool = False) -> dict:
    out = {k: p.get(k) for k in ("id", "name", "source_url", "status", "stage", "progress", "error", "duration",
                                 "width", "height", "language", "options", "created_at", "updated_at")}
    clips = db.q("SELECT * FROM clips WHERE project_id=? ORDER BY score DESC, idx", (p["id"],))
    out["clip_count"] = len(clips)
    out["ready_count"] = sum(1 for c in clips if c["status"] == "ready")
    first = next((c for c in clips if c.get("thumb")), None)
    out["thumb_url"] = f"/media/{p['id']}/clips/{first['thumb']}" if first else None
    if with_clips:
        out["clips"] = [_clip_out(c) for c in clips]
    return out


def _mask(v: str) -> str:
    return ("•" * 8 + v[-4:]) if v and len(v) > 8 else ("•" * len(v) if v else "")


def _need(row, what: str = "Not found"):
    if row is None:
        raise HTTPException(404, what)
    return row


def _port(request: Request) -> int:
    return request.url.port or load_settings().get("port", 8765)


def _redirect_uri(request: Request, platform: str) -> str:
    suffix = "/" if platform == "tiktok" else ""
    return f"http://localhost:{_port(request)}/auth/{platform}/callback{suffix}"


# ------------------------------------------------------------------ bootstrap / settings

@app.get("/api/bootstrap")
def bootstrap(request: Request) -> dict:
    return {"settings": get_settings(), "fonts": styles.font_list(), "templates": list_templates(),
            "accounts": get_accounts(request), "base_style": styles.BASE_STYLE}


@app.get("/api/settings")
def get_settings() -> dict:
    s = load_settings()
    key = s.get("anthropic_api_key", "")
    s["anthropic_api_key"] = _mask(key)
    s["has_api_key"] = bool(key)
    return s


@app.put("/api/settings")
def put_settings(patch: dict = Body(...)) -> dict:
    patch = dict(patch)
    if "anthropic_api_key" in patch and "•" in str(patch["anthropic_api_key"]):
        patch.pop("anthropic_api_key")
    if "modelmux_url" in patch:
        patch["modelmux_url"] = _gateway_url(str(patch["modelmux_url"]))
    save_settings(patch)
    return get_settings()


def _gateway_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if url and not re.match(r"^https?://[^\s/]+(:\d+)?(/\S*)?$", url):
        raise HTTPException(400, "The modelmux address must look like http://localhost:8787")
    return url


@app.post("/api/modelmux/test")
def test_modelmux(body: dict = Body(...)) -> dict:
    """Ask a modelmux gateway what it can do, so Settings can show it before anything is saved."""
    base = _gateway_url(str(body.get("url", "")))
    if not base:
        raise HTTPException(400, "Enter the modelmux address first.")
    try:
        health = requests.get(f"{base}/health", timeout=5).json()
        routes = requests.get(f"{base}/v1/routes", timeout=5).json()
    except (requests.RequestException, ValueError):
        raise HTTPException(502, f"Couldn't reach modelmux at {base}. Is it running?") from None
    return {"ok": bool(health.get("ok")), "providers": health.get("providers", []),
            "routes": sorted((routes.get("routes") or {}).keys()), "default_route": routes.get("defaultRoute")}


# ------------------------------------------------------------------ projects

@app.get("/api/projects")
def list_projects() -> list[dict]:
    return [_project_out(p) for p in db.q("SELECT * FROM projects ORDER BY created_at DESC")]


@app.post("/api/projects")
async def create_project(file: UploadFile | None = File(None), url: str = Form(""), path: str = Form(""),
                         name: str = Form(""), template_id: str = Form(""), clips: int = Form(0),
                         min_len: int = Form(0), max_len: int = Form(0), platforms: str = Form(""),
                         review: bool = Form(True)) -> dict:
    pid = new_id("v")
    pdir = project_dir(pid)
    src_path, label = None, name.strip()
    try:
        if file is not None and file.filename:
            ext = Path(file.filename).suffix.lower()
            if ext not in VIDEO_EXT:
                raise HTTPException(400, f"Unsupported file type {ext or '(none)'}")
            dest = pdir / f"source{ext}"
            with open(dest, "wb") as f:
                while chunk := await file.read(4 * 1024 * 1024):
                    f.write(chunk)
            src_path, label = str(dest), label or Path(file.filename).stem
        elif path.strip():
            p = Path(path.strip().strip('"')).expanduser()
            if not await run_in_threadpool(p.is_file) or p.suffix.lower() not in VIDEO_EXT:
                raise HTTPException(400, "That path is not a video file on this computer.")
            dest = pdir / f"source{p.suffix.lower()}"
            try:  # in a thread: a slow disk or a macOS folder-permission prompt must not freeze the app
                await run_in_threadpool(shutil.copy2, p, dest)
            except OSError:
                raise HTTPException(400, "Clipmill couldn't read that file. If macOS asked for permission "
                                         "to the folder, allow it, or drag the video in instead.")
            src_path, label = str(dest), label or p.stem
        elif url.strip():
            if not re.match(r"^https?://", url.strip()):
                raise HTTPException(400, "Enter a full link starting with http(s)://")
            label = label or url.strip()
        else:
            raise HTTPException(400, "Add a video file, a path or a link.")
    except HTTPException:
        shutil.rmtree(pdir, ignore_errors=True)
        raise
    s = load_settings()
    opts = {"template_id": template_id or s["default_template"], "clips": clips or s["clips_per_video"],
            "min_len": min_len or s["min_len"], "max_len": max_len or s["max_len"],
            "platforms": [p for p in platforms.split(",") if p in scheduler.PLATFORMS],
            "review": review, "origin": "manual"}
    db.insert("projects", {"id": pid, "name": label[:120] or "Untitled", "source_url": url.strip() or None,
                           "source_path": src_path, "status": "queued", "stage": "Queued", "progress": 0,
                           "options": opts, "created_at": now(), "updated_at": now()})
    enqueue("process_project", pid)
    return _project_out(db.get("projects", pid))


@app.get("/api/projects/{pid}")
def get_project(pid: str) -> dict:
    return _project_out(_need(db.get("projects", pid)), with_clips=True)


@app.post("/api/projects/{pid}/retry")
def retry_project(pid: str) -> dict:
    _need(db.get("projects", pid))
    db.update("projects", pid, {"status": "queued", "stage": "Queued", "error": None, "progress": 0})
    enqueue("process_project", pid)
    return get_project(pid)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str) -> dict:
    _need(db.get("projects", pid))
    db.execute("DELETE FROM posts WHERE clip_id IN (SELECT id FROM clips WHERE project_id=?)", (pid,))
    db.execute("DELETE FROM clips WHERE project_id=?", (pid,))
    db.delete("projects", pid)
    time.sleep(0.2)
    shutil.rmtree(PROJECTS / pid, ignore_errors=True)
    return {"ok": True}


# ------------------------------------------------------------------ clips

CLIP_FIELDS = {"start", "end", "title", "hook", "caption", "hashtags", "words", "style", "framing", "template_id"}


@app.get("/api/clips/{cid}")
def get_clip(cid: str) -> dict:
    c = _need(db.get("clips", cid))
    out = _clip_out(c, full=True)
    p = db.get("projects", c["project_id"])
    out["project"] = {"id": p["id"], "name": p["name"], "width": p["width"], "height": p["height"],
                      "duration": p["duration"]}
    return out


@app.patch("/api/clips/{cid}")
def patch_clip(cid: str, patch: dict = Body(...)) -> dict:
    c = _need(db.get("clips", cid))
    vals = {k: v for k, v in patch.items() if k in CLIP_FIELDS}
    if "style" in vals:
        vals["style"] = styles.normalize_style(vals["style"])
    if "framing" in vals:
        fr = dict(c.get("framing") or {})
        fr.update({k: v for k, v in vals["framing"].items() if k in ("mode", "track", "x")})
        vals["framing"] = fr
    lo, hi = c["preview_start"], c["preview_end"]
    if "start" in vals or "end" in vals:
        s = max(lo, float(vals.get("start", c["start"])))
        e = min(hi, float(vals.get("end", c["end"])))
        if e - s < 1:
            raise HTTPException(400, "A clip must be at least 1 second long.")
        vals["start"], vals["end"] = round(s, 3), round(e, 3)
    if c["status"] == "ready" and vals:
        vals["status"] = "edited"
    db.update("clips", cid, vals)
    return get_clip(cid)


@app.post("/api/clips/{cid}/render")
def render_clip(cid: str) -> dict:
    _need(db.get("clips", cid))
    db.update("clips", cid, {"status": "queued", "progress": 0, "error": None})
    enqueue("render_clip", cid)
    return get_clip(cid)


@app.delete("/api/clips/{cid}")
def delete_clip(cid: str) -> dict:
    c = _need(db.get("clips", cid))
    db.execute("DELETE FROM posts WHERE clip_id=?", (cid,))
    db.delete("clips", cid)
    d = PROJECTS / c["project_id"]
    for f in [c.get("preview")] + ([f"clips/{c['output']}", f"clips/{c['thumb']}"] if c.get("output") else []):
        if f:
            (d / f).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/clips/{cid}/download")
def download_clip(cid: str) -> FileResponse:
    c = _need(db.get("clips", cid))
    if not c.get("output"):
        raise HTTPException(409, "This clip has not been rendered yet.")
    slug = re.sub(r"[^\w\- ]+", "", c.get("title") or "clip").strip().replace(" ", "-")[:60] or "clip"
    return FileResponse(PROJECTS / c["project_id"] / "clips" / c["output"], media_type="video/mp4",
                        filename=f"{slug}.mp4")


@app.post("/api/clips/{cid}/publish")
def publish_clip(cid: str, body: dict = Body(...)) -> dict:
    c = _need(db.get("clips", cid))
    if c["status"] != "ready":
        raise HTTPException(409, "Render the latest edits before posting.")
    acc = load_accounts()
    when = body.get("when", "now")
    created = []
    for platform in body.get("platforms", []):
        if platform not in scheduler.PLATFORMS:
            continue
        st = {"youtube": youtube.status, "tiktok": tiktok.status, "instagram": instagram.status}[platform](
            acc.get(platform, {}))
        if not st["connected"]:
            raise HTTPException(400, f"Connect {platform} on the Accounts page first.")
        ov = (body.get("overrides") or {}).get(platform, {})
        created.append(_post_out(scheduler.create_post(c, platform, when, ov)))
    return {"posts": created}


# ------------------------------------------------------------------ posts

@app.get("/api/posts")
def list_posts() -> list[dict]:
    rows = db.q("SELECT p.*, c.title AS clip_title, c.thumb, c.project_id FROM posts p "
                "JOIN clips c ON c.id = p.clip_id ORDER BY COALESCE(p.scheduled_at, p.created_at) DESC LIMIT 300")
    out = []
    for r in rows:
        o = _post_out(r)
        o["clip_title"] = r["clip_title"]
        o["thumb_url"] = f"/media/{r['project_id']}/clips/{r['thumb']}" if r.get("thumb") else None
        out.append(o)
    return out


@app.patch("/api/posts/{post_id}")
def patch_post(post_id: str, patch: dict = Body(...)) -> dict:
    p = _need(db.get("posts", post_id))
    vals = {k: patch[k] for k in ("title", "description") if k in patch}
    if "scheduled_at" in patch and p["status"] in ("scheduled", "review"):
        vals["scheduled_at"] = float(patch["scheduled_at"])
        vals["status"] = "scheduled"
    db.update("posts", post_id, vals)
    return _post_out(db.get("posts", post_id))


@app.post("/api/posts/{post_id}/approve")
def approve_post(post_id: str) -> dict:
    _need(db.get("posts", post_id))
    return _post_out(scheduler.approve(post_id))


@app.post("/api/posts/{post_id}/now")
def post_now(post_id: str) -> dict:
    p = _need(db.get("posts", post_id))
    if p["status"] in ("review", "scheduled", "error", "cancelled"):
        db.update("posts", post_id, {"status": "queued", "scheduled_at": now(), "error": None})
        enqueue("publish_post", post_id)
    return _post_out(db.get("posts", post_id))


@app.delete("/api/posts/{post_id}")
def cancel_post(post_id: str) -> dict:
    p = _need(db.get("posts", post_id))
    if p["status"] in ("uploading", "processing"):
        raise HTTPException(409, "This post is uploading right now.")
    if p["status"] in ("published", "sent_to_inbox"):
        db.delete("posts", post_id)
    else:
        db.update("posts", post_id, {"status": "cancelled"})
    return {"ok": True}


# ------------------------------------------------------------------ templates

@app.get("/api/templates")
def list_templates() -> list[dict]:
    rows = db.q("SELECT * FROM templates ORDER BY builtin DESC, name")
    return [{"id": r["id"], "name": r["name"], "builtin": bool(r["builtin"]),
             "data": styles.normalize_style(r["data"])} for r in rows]


@app.post("/api/templates")
def create_template(body: dict = Body(...)) -> dict:
    tid = new_id("t")
    db.insert("templates", {"id": tid, "name": (body.get("name") or "My template")[:60],
                            "data": styles.normalize_style(body.get("data")), "builtin": 0, "updated_at": now()})
    return next(t for t in list_templates() if t["id"] == tid)


@app.put("/api/templates/{tid}")
def update_template(tid: str, body: dict = Body(...)) -> dict:
    row = _need(db.get("templates", tid))
    vals = {"updated_at": now()}
    if "name" in body:
        vals["name"] = body["name"][:60]
    if "data" in body:
        vals["data"] = styles.normalize_style(body["data"])
    db.update("templates", tid, vals)
    return next(t for t in list_templates() if t["id"] == row["id"])


@app.delete("/api/templates/{tid}")
def delete_template(tid: str) -> dict:
    row = _need(db.get("templates", tid))
    if row["builtin"]:
        raise HTTPException(400, "Built-in templates can't be deleted. Duplicate one to make your own.")
    db.delete("templates", tid)
    return {"ok": True}


@app.post("/api/uploads")
async def upload_asset(file: UploadFile = File(...)) -> dict:
    from PIL import Image

    name = new_id("logo_") + ".png"
    tmp = UPLOADS / (name + ".tmp")
    tmp.write_bytes(await file.read())
    try:
        Image.open(tmp).convert("RGBA").save(UPLOADS / name)
    except Exception:
        raise HTTPException(400, "That file isn't an image Clipmill can read.")
    finally:
        tmp.unlink(missing_ok=True)
    return {"file": name, "url": f"/uploads/{name}"}


# ------------------------------------------------------------------ accounts + OAuth

@app.get("/api/accounts")
def get_accounts(request: Request) -> dict:
    acc = load_accounts()
    out = {}
    for name, mod in (("youtube", youtube), ("tiktok", tiktok), ("instagram", instagram)):
        a = acc.get(name, {})
        info = mod.status(a)
        info["fields"] = {k: (_mask(v) if k in SECRET_KEYS else v) for k, v in a.items()
                          if k in ("client_id", "client_secret", "client_key", "mode", "privacy", "app_id")}
        if name in OAUTH:
            info["redirect_uri"] = _redirect_uri(request, name)
        out[name] = info
    return out


@app.put("/api/accounts/{platform}")
def put_account(platform: str, request: Request, body: dict = Body(...)) -> dict:
    allowed = {"youtube": {"client_id", "client_secret"},
               "tiktok": {"client_key", "client_secret", "mode", "privacy"},
               "instagram": {"app_id"}}.get(platform)
    if allowed is None:
        raise HTTPException(404, "Unknown platform")
    vals = {k: str(v).strip() for k, v in body.items() if k in allowed and "•" not in str(v)}
    save_account(platform, vals)
    return get_accounts(request)


@app.delete("/api/accounts/{platform}")
def disconnect(platform: str, request: Request) -> dict:
    acc = load_accounts().get(platform, {})
    keep = {k: v for k, v in acc.items() if k in ("client_id", "client_secret", "client_key", "mode", "privacy", "app_id")}
    save_account(platform, keep, replace=True)
    return get_accounts(request)


@app.post("/api/accounts/instagram/connect")
def connect_instagram(request: Request, body: dict = Body(...)) -> dict:
    try:
        instagram.connect(body.get("token", ""), body.get("app_id", ""), body.get("app_secret", ""))
    except instagram.PublishError as e:
        raise HTTPException(400, str(e))
    except requests.RequestException:  # its message holds the full URL, tokens included
        raise HTTPException(502, "Couldn't reach Instagram. Check your internet connection.") from None
    return get_accounts(request)


@app.get("/api/accounts/tiktok/creator")
def tiktok_creator() -> dict:
    try:
        return tiktok.creator_info(load_accounts().get("tiktok", {}))
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/auth/{platform}/start")
def oauth_start(platform: str, request: Request):
    mod = OAUTH.get(platform)
    if mod is None:
        raise HTTPException(404)
    state = secrets.token_urlsafe(24)
    try:
        url, extra = mod.auth_url(load_accounts().get(platform, {}), _redirect_uri(request, platform), state)
    except Exception as e:
        return RedirectResponse(f"/#/accounts?error={quote(f'{platform}: {str(e)[:120]}')}")
    _oauth_state[state] = {"platform": platform, "extra": extra, "t": time.time()}
    return RedirectResponse(url)


@app.get("/auth/{platform}/callback")
@app.get("/auth/{platform}/callback/")
def oauth_callback(platform: str, request: Request, code: str = "", state: str = "", error: str = "",
                   error_description: str = ""):
    st = _oauth_state.pop(state, None)
    if error or not code:
        return RedirectResponse(f"/#/accounts?error={quote(f'{platform}: ' + (error_description or error or 'cancelled')[:120])}")
    if st is None or st["platform"] != platform:
        return RedirectResponse(f"/#/accounts?error={quote(f'{platform}: login expired, try again')}")
    try:
        OAUTH[platform].exchange(load_accounts().get(platform, {}), code, _redirect_uri(request, platform),
                                 st["extra"])
    except Exception as e:
        return RedirectResponse(f"/#/accounts?error={quote(f'{platform}: {str(e)[:150]}')}")
    return RedirectResponse(f"/#/accounts?connected={platform}")


# ------------------------------------------------------------------ autopilot + activity

@app.get("/api/autopilot")
def get_autopilot() -> dict:
    ap = load_settings()["autopilot"]
    folder = Path(ap["watch_dir"]).expanduser()
    waiting = [f.name for f in folder.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXT] if folder.is_dir() else []
    return {**ap, "status": {"last_scan": autopilot.last_scan, "error": autopilot.last_error, "waiting": waiting,
                             "folder_exists": folder.is_dir()}}


@app.put("/api/autopilot")
def put_autopilot(body: dict = Body(...)) -> dict:
    keys = set(config.DEFAULT_AUTOPILOT)
    save_settings({"autopilot": {k: v for k, v in body.items() if k in keys}})
    return get_autopilot()


@app.get("/api/activity")
def activity() -> list[dict]:
    return db.q("SELECT id, kind, ref, status, error, created_at, started_at, finished_at FROM jobs "
                "ORDER BY id DESC LIMIT 50")


@app.exception_handler(Exception)
async def _err(request: Request, exc: Exception):
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)
