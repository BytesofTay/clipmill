"""TikTok Content Posting API: Login Kit for Desktop (PKCE) + chunked FILE_UPLOAD.

mode "draft"  -> /v2/post/publish/inbox/video/init/  (lands in the creator's TikTok inbox to finish posting)
mode "direct" -> /v2/post/publish/video/init/        (posts straight to the profile; unaudited apps are
                                                       limited to private posts on private accounts)
"""
from __future__ import annotations

import hashlib
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

from .. import config

API = "https://open.tiktokapis.com"
SCOPES = "user.info.basic,video.publish,video.upload"
MB = 1024 * 1024


class PublishError(RuntimeError):
    pass


def configured(acc: dict) -> bool:
    return bool(acc.get("client_key") and acc.get("client_secret"))


def status(acc: dict) -> dict:
    return {"configured": configured(acc), "connected": bool(acc.get("refresh_token")),
            "name": acc.get("display_name", ""), "mode": acc.get("mode", "draft")}


def auth_url(acc: dict, redirect_uri: str, state: str) -> tuple[str, dict]:
    if not configured(acc):
        raise PublishError("Add your TikTok client key and secret first.")
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = hashlib.sha256(verifier.encode()).hexdigest()  # TikTok desktop PKCE uses hex
    params = {"client_key": acc["client_key"], "scope": SCOPES, "response_type": "code",
              "redirect_uri": redirect_uri, "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256"}
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(params), {"verifier": verifier}


def _save(tok: dict) -> dict:
    if "access_token" not in tok:
        raise PublishError(f"TikTok token error: {tok.get('error_description') or tok}")
    return config.save_account("tiktok", {
        "access_token": tok["access_token"], "expires_at": time.time() + int(tok.get("expires_in", 86400)) - 60,
        "refresh_token": tok.get("refresh_token", ""), "open_id": tok.get("open_id", ""),
        "scope": tok.get("scope", "")})


def exchange(acc: dict, code: str, redirect_uri: str, extra: dict) -> dict:
    r = requests.post(f"{API}/v2/oauth/token/", timeout=30,
                      headers={"Content-Type": "application/x-www-form-urlencoded"},
                      data={"client_key": acc["client_key"], "client_secret": acc["client_secret"],
                            "code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri,
                            "code_verifier": extra.get("verifier", "")})
    acc = _save(r.json())
    u = requests.get(f"{API}/v2/user/info/", params={"fields": "open_id,display_name,avatar_url"},
                     headers={"Authorization": f"Bearer {acc['access_token']}"}, timeout=30)
    try:
        name = u.json()["data"]["user"].get("display_name", "")
        acc = config.save_account("tiktok", {"display_name": name})
    except (KeyError, ValueError):
        pass
    return acc


def access_token(acc: dict) -> str:
    if acc.get("access_token") and acc.get("expires_at", 0) > time.time():
        return acc["access_token"]
    if not acc.get("refresh_token"):
        raise PublishError("TikTok is not connected.")
    r = requests.post(f"{API}/v2/oauth/token/", timeout=30,
                      headers={"Content-Type": "application/x-www-form-urlencoded"},
                      data={"client_key": acc["client_key"], "client_secret": acc["client_secret"],
                            "grant_type": "refresh_token", "refresh_token": acc["refresh_token"]})
    return _save(r.json())["access_token"]


def _call(token: str, path: str, body: dict) -> dict:
    r = requests.post(f"{API}{path}", json=body, timeout=60,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
    try:
        js = r.json()
    except ValueError:
        raise PublishError(f"TikTok returned HTTP {r.status_code}: {r.text[:200]}")
    err = js.get("error", {})
    if err.get("code") not in (None, "ok"):
        raise PublishError(f"TikTok: {err.get('code')} - {err.get('message', '')}")
    return js.get("data", {})


def creator_info(acc: dict) -> dict:
    return _call(access_token(acc), "/v2/post/publish/creator_info/query/", {})


def _chunks(size: int) -> tuple[int, int]:
    if size < 5 * MB:
        return size, 1
    chunk = min(size, 10 * MB)
    return chunk, max(1, size // chunk)  # remainder rides on the last chunk


def publish(acc: dict, path: Path, post: dict, progress=None) -> dict:
    token = access_token(acc)
    size = path.stat().st_size
    chunk, count = _chunks(size)
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    opts = post.get("options") or {}
    mode = opts.get("tiktok_mode") or acc.get("mode", "draft")
    username = ""
    if mode == "direct":
        info = creator_info(acc)
        username = info.get("creator_username", "")
        allowed = info.get("privacy_level_options") or ["SELF_ONLY"]
        privacy = opts.get("privacy") or acc.get("privacy") or "PUBLIC_TO_EVERYONE"
        if privacy not in allowed:
            privacy = "SELF_ONLY" if "SELF_ONLY" in allowed else allowed[0]
        body = {"post_info": {
            "title": (post.get("description") or post.get("title") or "")[:2200],
            "privacy_level": privacy,
            "disable_comment": bool(opts.get("disable_comment", info.get("comment_disabled", False))),
            "disable_duet": bool(opts.get("disable_duet", info.get("duet_disabled", False))),
            "disable_stitch": bool(opts.get("disable_stitch", info.get("stitch_disabled", False))),
            "video_cover_timestamp_ms": 1000,
            "is_aigc": bool(opts.get("is_aigc", False)),
        }, "source_info": source}
        data = _call(token, "/v2/post/publish/video/init/", body)
    else:
        data = _call(token, "/v2/post/publish/inbox/video/init/", {"source_info": source})
    publish_id, upload_url = data["publish_id"], data["upload_url"]

    with open(path, "rb") as f:
        for i in range(count):
            start = i * chunk
            length = size - start if i == count - 1 else chunk
            f.seek(start)
            body = f.read(length)
            r = requests.put(upload_url, data=body, timeout=600, headers={
                "Content-Type": "video/mp4", "Content-Length": str(length),
                "Content-Range": f"bytes {start}-{start + length - 1}/{size}"})
            if r.status_code not in (200, 201, 206):
                raise PublishError(f"TikTok chunk upload failed (HTTP {r.status_code}): {r.text[:200]}")
            if progress:
                progress((i + 1) / count * 0.8, "Uploading to TikTok")

    deadline = time.time() + 600
    while time.time() < deadline:
        st = _call(token, "/v2/post/publish/status/fetch/", {"publish_id": publish_id})
        s = st.get("status", "")
        if s == "FAILED":
            raise PublishError(f"TikTok rejected the video: {st.get('fail_reason', 'unknown reason')}")
        if s == "SEND_TO_USER_INBOX":
            return {"remote_id": publish_id, "url": "", "status": "sent_to_inbox",
                    "note": "Sent to your TikTok inbox. Open TikTok to finish posting."}
        if s == "PUBLISH_COMPLETE":
            ids = st.get("publicaly_available_post_id") or []
            url = f"https://www.tiktok.com/@{username}/video/{ids[0]}" if ids and username else ""
            return {"remote_id": str(ids[0]) if ids else publish_id, "url": url, "status": "published",
                    "note": "" if ids else "Posted. TikTok hasn't made it public yet (private post or still in review)."}
        if progress:
            progress(0.9, "TikTok is processing")
        time.sleep(5)
    return {"remote_id": publish_id, "url": "", "status": "processing",
            "note": "TikTok is still processing this post."}
