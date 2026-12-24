"""Send snapshots from a video feed to AAIP.

Reads a camera stream (RTSP/HTTP), a webcam number or a video file with OpenCV and
posts one JPEG every few seconds. Run it on a computer near the camera: the camera's
address and password stay there and are never sent to AAIP.

    pip install opencv-python-headless
    set AAIP_DEVICE_KEY=...            (PowerShell: $env:AAIP_DEVICE_KEY = "...")
    python tools/camera_bridge.py --video rtsp://camera/stream --source SRC-XXXX

Only connect cameras you are authorised to use.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime

import cv2


def send(url: str, key: str, jpeg: bytes) -> tuple[bool, str]:
    """Return (retry_is_useful, message)."""
    req = urllib.request.Request(  # noqa: S310 - main() only allows http(s)
        url,
        data=jpeg,
        headers={"X-Device-Key": key, "X-Captured-At": datetime.now(UTC).isoformat(), "Content-Type": "image/jpeg"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
            return True, f"sent {len(jpeg) // 1024} KB ({r.status})"
    except urllib.error.HTTPError as exc:
        # wrong key or disabled source will not fix itself
        return exc.code not in (401, 403), f"rejected ({exc.code}): {exc.read(300).decode('utf-8', 'replace')}"
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        return True, f"cannot reach AAIP: {exc}"


def main() -> int:
    p = argparse.ArgumentParser(description="Send snapshots from a video feed to AAIP")
    p.add_argument("--video", required=True, help="stream address, webcam number (0) or video file")
    p.add_argument("--source", required=True, help="AAIP source ID, e.g. SRC-1A2B3C4D")
    p.add_argument("--url", default="http://localhost:3000", help="AAIP address")
    p.add_argument("--every", type=float, default=5.0, help="seconds between snapshots (minimum 1)")
    p.add_argument("--max-width", type=int, default=1280)
    p.add_argument("--count", type=int, default=0, help="stop after this many snapshots (0 = keep going)")
    a = p.parse_args()
    key = os.environ.get("AAIP_DEVICE_KEY", "")
    if not key:
        p.error("set the AAIP_DEVICE_KEY environment variable to the source's device key")
    base = urllib.parse.urlsplit(a.url)
    if base.scheme not in ("http", "https"):
        p.error("--url must start with http:// or https://")
    if base.scheme == "http" and base.hostname not in ("localhost", "127.0.0.1", "::1"):
        print("Warning: http:// sends the device key unencrypted. Use https:// outside a trusted network.")
    target = f"{a.url.rstrip('/')}/api/ingest/{urllib.parse.quote(a.source)}/frame"
    is_file = os.path.isfile(a.video)
    video = int(a.video) if a.video.isdigit() else a.video
    every, sent, wait = max(1.0, a.every), 0, 2.0
    while True:
        cap = cv2.VideoCapture(video)
        next_at = time.monotonic()
        delay = 1 / (cap.get(cv2.CAP_PROP_FPS) or 25) if is_file else 0
        while cap.isOpened():
            ok, img = cap.read()  # keep reading so a live stream never falls behind
            if not ok:
                break
            wait = 2.0
            if delay:
                time.sleep(delay)
            if time.monotonic() < next_at:
                continue
            next_at = time.monotonic() + every
            h, w = img.shape[:2]
            if w > a.max_width:
                img = cv2.resize(img, (a.max_width, round(h * a.max_width / w)), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                continue
            retry, message = send(target, key, buf.tobytes())
            print(f"{datetime.now():%H:%M:%S} {message}", flush=True)
            if not retry:
                return 1
            sent += 1
            if a.count and sent >= a.count:
                return 0
        cap.release()
        if is_file:
            return 0 if sent else 1
        print(f"Video feed unavailable; trying again in {wait:.0f} s", flush=True)
        time.sleep(wait)
        wait = min(wait * 2, 60)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
