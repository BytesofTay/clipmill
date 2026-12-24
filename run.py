#!/usr/bin/env python3
"""Start Clipmill: python run.py  (then open http://localhost:8765)"""
import argparse
import os
import shutil
import sys
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(description="Clipmill: turn long videos into captioned vertical clips.")
    ap.add_argument("--port", type=int, default=None, help="port to listen on (default 8765)")
    ap.add_argument("--host", default="127.0.0.1", help="interface to bind (default: this computer only)")
    ap.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="extra host name or IP the browser may use to reach Clipmill (with --host)")
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    a = ap.parse_args()
    if sys.version_info < (3, 10):
        sys.exit("Clipmill needs Python 3.10 or newer.")
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        sys.exit("ffmpeg isn't installed (or isn't on PATH). See README.md, step 1.")
    from clipmill.config import load_settings

    port = a.port or int(load_settings().get("port", 8765))
    url = f"http://localhost:{port}"
    print(f"\n  Clipmill is running at {url}\n  Press Ctrl+C to stop.\n")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    hosts = a.allow_host + ([a.host] if a.host not in ("127.0.0.1", "0.0.0.0", "::") else [])
    if hosts:
        os.environ["CLIPMILL_ALLOWED_HOSTS"] = ",".join(hosts)
    import uvicorn

    uvicorn.run("clipmill.server:app", host=a.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
