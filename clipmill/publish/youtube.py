"""YouTube Shorts upload via the YouTube Data API v3 (OAuth web flow + resumable upload)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

from .. import config

SCOPES = ("https://www.googleapis.com/auth/youtube.upload "
          "https://www.googleapis.com/auth/youtube.readonly")
TOKEN_URL = "https://oauth2.googleapis.com/token"
CHUNK = 8 * 1024 * 1024  # multiple of 256 KiB


class PublishError(RuntimeError):
    pass


def configured(acc: dict) -> bool:
    return bool(acc.get("client_id") and acc.get("client_secret"))


def status(acc: dict) -> dict:
    return {"configured": configured(acc), "connected": bool(acc.get("refresh_token")),
            "name": acc.get("channel_title", ""), "id": acc.get("channel_id", "")}


def auth_url(acc: dict, redirect_uri: str, state: str) -> tuple[str, dict]:
    if not configured(acc):
        raise PublishError("Add your Google OAuth client ID and secret first.")
    params = {"client_id": acc["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
              "scope": SCOPES, "access_type": "offline", "prompt": "consent",
              "include_granted_scopes": "true", "state": state}
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), {}


def _save_tokens(tok: dict) -> dict:
    data = {"access_token": tok["access_token"], "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 60}
    if tok.get("refresh_token"):
        data["refresh_token"] = tok["refresh_token"]
    return config.save_account("youtube", data)


def exchange(acc: dict, code: str, redirect_uri: str, extra: dict) -> dict:
    r = requests.post(TOKEN_URL, data={"code": code, "client_id": acc["client_id"],
                                       "client_secret": acc["client_secret"], "redirect_uri": redirect_uri,
                                       "grant_type": "authorization_code"}, timeout=30)
    if r.status_code != 200:
        raise PublishError(f"Google token exchange failed: {r.text[:300]}")
    acc = _save_tokens(r.json())
    ch = requests.get("https://www.googleapis.com/youtube/v3/channels",
                      params={"part": "snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {acc['access_token']}"}, timeout=30)
    items = ch.json().get("items", []) if ch.ok else []
    if items:
        acc = config.save_account("youtube", {"channel_title": items[0]["snippet"]["title"],
                                              "channel_id": items[0]["id"]})
    return acc


def access_token(acc: dict) -> str:
    if acc.get("access_token") and acc.get("expires_at", 0) > time.time():
        return acc["access_token"]
    if not acc.get("refresh_token"):
        raise PublishError("YouTube is not connected.")
    r = requests.post(TOKEN_URL, data={"client_id": acc["client_id"], "client_secret": acc["client_secret"],
                                       "refresh_token": acc["refresh_token"], "grant_type": "refresh_token"},
                      timeout=30)
    if r.status_code != 200:
        raise PublishError(f"YouTube token refresh failed, reconnect the account: {r.text[:200]}")
    return _save_tokens(r.json())["access_token"]


def publish(acc: dict, path: Path, post: dict, progress=None) -> dict:
    token = access_token(acc)
    size = path.stat().st_size
    opts = post.get("options") or {}
    title = (post.get("title") or "New short")[:100]
    desc = post.get("description") or ""
    if "#shorts" not in (title + desc).lower():
        desc = (desc + "\n\n#Shorts").strip()
    tags = [t.lstrip("#") for t in opts.get("hashtags", [])][:15]
    meta = {"snippet": {"title": title, "description": desc[:5000], "tags": tags, "categoryId": "22"},
            "status": {"privacyStatus": opts.get("privacy") or config.load_settings().get("youtube_privacy", "public"),
                       "selfDeclaredMadeForKids": False}}
    r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos",
                      params={"uploadType": "resumable", "part": "snippet,status"},
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json; charset=UTF-8",
                               "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"},
                      data=json.dumps(meta), timeout=60)
    if r.status_code != 200 or "Location" not in r.headers:
        raise PublishError(f"YouTube refused the upload: {r.text[:400]}")
    url = r.headers["Location"]
    video = None
    pos = 0
    retries = 0
    with open(path, "rb") as f:
        while video is None:
            f.seek(pos)
            chunk = f.read(CHUNK)
            end = pos + len(chunk) - 1
            try:
                r = requests.put(url, data=chunk, timeout=300,
                                 headers={"Authorization": f"Bearer {token}", "Content-Length": str(len(chunk)),
                                          "Content-Range": f"bytes {pos}-{end}/{size}"})
            except requests.RequestException:
                r = None
            if r is not None and r.status_code in (200, 201):
                video = r.json()
            elif r is not None and r.status_code == 308:
                rng = r.headers.get("Range")
                pos = int(rng.rsplit("-", 1)[1]) + 1 if rng else 0
                retries = 0
            elif retries < 5 and (r is None or r.status_code >= 500):
                retries += 1
                time.sleep(2 ** retries)
                q = requests.put(url, headers={"Authorization": f"Bearer {token}", "Content-Length": "0",
                                               "Content-Range": f"bytes */{size}"}, timeout=60)
                if q.status_code in (200, 201):
                    video = q.json()
                rng = q.headers.get("Range")
                pos = int(rng.rsplit("-", 1)[1]) + 1 if rng else 0
            else:
                raise PublishError(f"YouTube upload failed: {r.text[:400] if r is not None else 'network error'}")
            if progress:
                progress(min(pos / size, 1.0), "Uploading to YouTube")
    vid = video["id"]
    state = video.get("status", {}).get("privacyStatus", "")
    return {"remote_id": vid, "url": f"https://youtube.com/shorts/{vid}", "status": "published",
            "note": "Uploaded as private: unverified Google API projects are locked to private until audited."
            if state == "private" and meta["status"]["privacyStatus"] != "private" else ""}
