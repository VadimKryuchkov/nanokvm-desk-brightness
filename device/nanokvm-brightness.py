#!/usr/bin/env python3
"""Minimal HTTP bridge for the NanoKVM Pro (Desk) LCD backlight.

The NanoKVM web app has no brightness API, but the panel backlight is a standard
kernel class device, so anything that can speak HTTP can drive it. This bridge
exposes just that:

    GET  /brightness        -> {"value": 51, "max": 100}
    POST /brightness        -> body {"value": 51}   (0..100 scale, 0 = off)
    GET  /health            -> {"ok": true, "value": 51}

Auth: header ``X-Auth-Token: <token>`` or ``?token=<token>``. The token lives in
``/etc/nanokvm-brightness.token`` (mode 600). A POST also drops a marker file so
that the schedule timer (lcd-brightness.sh auto) leaves the manual value alone
for a while.

Standard library only: no pip packages on the device.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DEFAULTS = {
    "host": os.environ.get("HOST", "0.0.0.0"),
    "port": int(os.environ.get("PORT", "8099")),
    "bl_root": os.environ.get("BL_ROOT", "/sys/class/backlight/backlight"),
    "token_file": os.environ.get("TOKEN_FILE", "/etc/nanokvm-brightness.token"),
    "marker": os.environ.get("MARKER", "/run/nanokvm-brightness.manual"),
    # Comma separated address prefixes that may talk to the bridge, e.g.
    # "192.168.1.,10.0.0." Leave empty to accept any client (token still needs
    # to match). Loopback is always allowed.
    "allow": os.environ.get("ALLOW", ""),
}

CONF: dict = {}
TOKEN = ""


def load_token(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            token = fh.read().strip()
    except OSError as exc:
        sys.exit(f"nanokvm-brightness: cannot read token file {path}: {exc}")
    if len(token) < 8:
        sys.exit(f"nanokvm-brightness: token in {path} is empty or too short")
    return token


def bl_path(name: str) -> str:
    return os.path.join(CONF["bl_root"], name)


def read_max() -> int:
    try:
        with open(bl_path("max_brightness"), encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return 100


def read_level() -> int:
    with open(bl_path("brightness"), encoding="utf-8") as fh:
        return int(fh.read().strip())


def write_level(value: int) -> int:
    """Write a 0..100 level, scaled to max_brightness. Returns the raw level."""
    level = max(0, min(100, int(value)))
    maximum = read_max()
    raw = level if maximum == 100 else int(round(level * maximum / 100.0))
    with open(bl_path("brightness"), "w", encoding="utf-8") as fh:
        fh.write(f"{raw}\n")
    try:
        with open(CONF["marker"], "w", encoding="utf-8") as fh:
            fh.write(f"{int(time.time())}\n")
    except OSError:
        pass
    return raw


def allowed_network(peer: str) -> bool:
    if peer.startswith("127."):
        return True
    prefixes = [p.strip() for p in CONF["allow"].split(",") if p.strip()]
    if not prefixes:
        return True
    return any(peer.startswith(p) for p in prefixes)


class Handler(BaseHTTPRequestHandler):
    server_version = "nanokvm-brightness/1.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("nanokvm-brightness: %s\n" % (fmt % args))

    def reply(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def authorised(self) -> bool:
        if not allowed_network(self.client_address[0]):
            self.reply(403, {"error": "client network not allowed"})
            return False
        query = parse_qs(urlparse(self.path).query)
        supplied = self.headers.get("X-Auth-Token") or (query.get("token") or [""])[0]
        if not secrets.compare_digest(supplied, TOKEN):
            self.reply(401, {"error": "bad or missing token"})
            return False
        return True

    def route(self) -> str:
        return urlparse(self.path).path.rstrip("/") or "/"

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        path = self.route()
        if path not in ("/brightness", "/health"):
            self.reply(404, {"error": "not found"})
            return
        if not self.authorised():
            return
        try:
            value = read_level()
        except OSError as exc:
            self.reply(500, {"ok": False, "error": str(exc)})
            return
        if path == "/health":
            self.reply(200, {"ok": True, "value": value})
        else:
            self.reply(200, {"value": value, "max": read_max()})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if self.route() != "/brightness":
            self.reply(404, {"error": "not found"})
            return
        if not self.authorised():
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            value = int(payload["value"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self.reply(400, {"error": f'need {{"value": 0..100}}: {exc}'})
            return
        except OSError as exc:
            self.reply(500, {"error": str(exc)})
            return
        try:
            raw = write_level(value)
        except OSError as exc:
            self.reply(500, {"error": str(exc)})
            return
        self.reply(200, {"value": raw, "max": read_max()})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NanoKVM Desk backlight HTTP bridge")
    parser.add_argument("--host", default=DEFAULTS["host"], help="bind address (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULTS["port"], help="TCP port (default 8099)")
    parser.add_argument("--bl-root", default=DEFAULTS["bl_root"], help="backlight class device directory")
    parser.add_argument("--token-file", default=DEFAULTS["token_file"], help="file holding the shared token")
    parser.add_argument("--marker", default=DEFAULTS["marker"], help="manual-override marker file")
    parser.add_argument("--allow", default=DEFAULTS["allow"], help="comma separated allowed address prefixes")
    return parser.parse_args()


def main() -> None:
    global CONF, TOKEN
    args = parse_args()
    CONF = {
        "host": args.host,
        "port": args.port,
        "bl_root": args.bl_root,
        "token_file": args.token_file,
        "marker": args.marker,
        "allow": args.allow,
    }
    TOKEN = load_token(args.token_file)
    if not os.access(bl_path("brightness"), os.W_OK):
        sys.exit(f"nanokvm-brightness: {bl_path('brightness')} is missing or not writable (run as root, Desk SKU only)")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    sys.stderr.write(
        "nanokvm-brightness: serving on %s:%d (allow=%r)\n"
        % (args.host, args.port, args.allow or "any")
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
