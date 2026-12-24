"""Instagram Reels via the Instagram API with Facebook Login (resumable upload through rupload.facebook.com).

Connect by pasting a user access token from Meta's Graph API Explorer with the permissions
instagram_basic, instagram_content_publish, pages_show_list and pages_read_engagement.
Clipmill finds the Instagram professional account linked to your Facebook Page.
"""
from __future__ import annotations

import time
from pathlib import Path

import requests

from .. import config


class PublishError(RuntimeError):
    pass


def _graph() -> str:
    return f"https://graph.facebook.com/{config.load_settings().get('instagram_api_version', 'v25.0')}"


def status(acc: dict) -> dict:
    left = acc.get("expires_at", 0) - time.time() if acc.get("expires_at") else None
    return {"configured": True, "connected": bool(acc.get("ig_user_id")), "name": acc.get("username", ""),
            "page": acc.get("page_name", ""), "days_left": int(left // 86400) if left else None}


def _err(r: requests.Response) -> str:
    try:
        e = r.json().get("error", {})
        return f"{e.get('message', r.text[:200])} (code {e.get('code')}, subcode {e.get('error_subcode')})"
    except ValueError:
        return r.text[:200]


def connect(token: str, app_id: str = "", app_secret: str = "") -> dict:
    token = token.strip()
    if not token:
        raise PublishError("Paste an access token first.")
    expires_at = None
    if app_id and app_secret:
        r = requests.get(f"{_graph()}/oauth/access_token", timeout=30, params={
            "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
            "fb_exchange_token": token})
        if not r.ok:
            raise PublishError(f"Could not exchange for a long-lived token: {_err(r)}")
        js = r.json()
        token = js["access_token"]
        if js.get("expires_in"):
            expires_at = time.time() + int(js["expires_in"])
    r = requests.get(f"{_graph()}/me/accounts", timeout=30, params={
        "fields": "name,access_token,instagram_business_account{id,username}", "access_token": token})
    if not r.ok:
        raise PublishError(f"Token check failed: {_err(r)}")
    pages = [p for p in r.json().get("data", []) if p.get("instagram_business_account")]
    if not pages:
        raise PublishError("No Instagram professional account is linked to a Facebook Page this token can manage.")
    page = pages[0]
    data = {"user_token": token, "page_token": page.get("access_token", ""), "page_name": page.get("name", ""),
            "ig_user_id": page["instagram_business_account"]["id"],
            "username": page["instagram_business_account"].get("username", ""),
            "app_id": app_id, "app_secret": app_secret, "expires_at": expires_at}
    return config.save_account("instagram", data, replace=True)


def publish(acc: dict, path: Path, post: dict, progress=None) -> dict:
    if not acc.get("ig_user_id"):
        raise PublishError("Instagram is not connected.")
    g = _graph()
    tokens = [t for t in (acc.get("page_token"), acc.get("user_token")) if t]
    caption = (post.get("description") or post.get("title") or "")[:2200]
    last_err = ""
    for token in tokens:
        r = requests.post(f"{g}/{acc['ig_user_id']}/media", timeout=60, data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption,
            "share_to_feed": "true", "access_token": token})
        if r.ok:
            break
        last_err = _err(r)
    else:
        raise PublishError(f"Instagram refused the reel: {last_err}")
    js = r.json()
    cid = js["id"]
    upload_uri = js.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{g.rsplit('/', 1)[1]}/{cid}"
    size = path.stat().st_size
    if progress:
        progress(0.1, "Uploading to Instagram")
    with open(path, "rb") as f:
        up = requests.post(upload_uri, data=f, timeout=900, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
    if not up.ok:
        raise PublishError(f"Instagram upload failed: {_err(up)}")
    deadline = time.time() + 900
    while True:
        s = requests.get(f"{g}/{cid}", params={"fields": "status_code,status", "access_token": token}, timeout=30)
        code = s.json().get("status_code", "") if s.ok else ""
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram could not process the video: {s.json().get('status', code)}")
        if time.time() > deadline:
            raise PublishError("Instagram took too long to process the video.")
        if progress:
            progress(0.6, "Instagram is processing")
        time.sleep(15)
    pub = requests.post(f"{g}/{acc['ig_user_id']}/media_publish", timeout=60,
                        data={"creation_id": cid, "access_token": token})
    if not pub.ok:
        raise PublishError(f"Instagram publish failed: {_err(pub)}")
    media_id = pub.json()["id"]
    link = requests.get(f"{g}/{media_id}", params={"fields": "permalink", "access_token": token}, timeout=30)
    url = link.json().get("permalink", "") if link.ok else ""
    return {"remote_id": media_id, "url": url, "status": "published", "note": ""}
