# SPDX-License-Identifier: GPL-3.0-or-later
"""The menu: a small web page served on this computer only.

`python3 -m raspberry menu` starts it and opens the browser. It listens on 127.0.0.1, answers only to
requests whose Host is the loopback address, and every call to /api needs the token that is written
into the page when it is served, so another web page open in your browser cannot drive it.
"""
from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import catalog as cat
from . import crypto, pkgtool
from .settings import SettingsError
from .version import ABI, VERSION
from .workspace import Workspace

UI = Path(__file__).resolve().parent / "ui"
ASSETS = Path(__file__).resolve().parent.parent / "assets"
MAX_BODY = 1 << 20


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.game_id = ""
        self.lines: list[str] = []
        self.result: dict | None = None

    def snapshot(self, since: int = 0) -> dict:
        with self.lock:
            return {"running": self.running, "game_id": self.game_id, "lines": self.lines[since:], "next": len(self.lines), "result": self.result}


class App:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.token = secrets.token_urlsafe(24)
        self.job = Job()

    # ---- state
    def state(self) -> dict:
        ws = self.ws
        s = ws.settings()
        games = []
        for g in ws.scan():
            d = g.to_dict()
            d["title_id"] = f"{g.title_id:016x}" if g.title_id else ""   # a u64 does not survive JSON in a browser
            d["last"] = ws.last_result(g.id)
            games.append(d)
        return {
            "version": VERSION, "abi": ABI, "root": str(ws.root.resolve()),
            "games": games,
            "catalog": [x.to_dict() for x in ws.catalog().games],
            "settings": s.visible(s["language"]), "settings_notes": s.notes,
            "storage": ws.storage_info(),
            "keys": ws.keys().describe(), "firmware": ws.firmware().to_dict(),
            "crypto_ok": crypto.available(),
            "toolchain_missing": pkgtool.missing_toolchain_parts(),
            "tiers": list(cat.TIERS), "statuses": list(cat.STATUSES),
        }

    # ---- actions
    def set_settings(self, body: dict) -> dict:
        s = self.ws.settings()
        for k, v in body.items():
            s.set(k, v)
        s.save(self.ws.settings_path)
        return {"ok": True}

    def catalog_action(self, body: dict) -> dict:
        c = self.ws.catalog()
        # only entries the user wrote go in games.json, never the shipped defaults
        user = cat.Catalog.load(self.ws.catalog_path)
        if body.get("action") == "remove":
            ok = user.remove(str(body.get("id", "")))
            user.save(self.ws.catalog_path)
            return {"ok": ok}
        raw = body.get("game") or {}
        g = cat.Game(str(raw.get("id") or cat.slug(str(raw.get("name", "")))), str(raw.get("name", "")).strip(), raw.get("tier", "switch1"),
                     str(raw.get("title_id", "")).strip(), [str(x).strip() for x in raw.get("match_names", []) if str(x).strip()],
                     raw.get("status", "untested"), str(raw.get("notes", "")), str(raw.get("tested_on", "")))
        user.upsert(g)
        user.save(self.ws.catalog_path)
        return {"ok": True, "id": g.id}

    def start_build(self, body: dict) -> tuple[int, dict]:
        gid = str(body.get("game_id", ""))
        if gid not in {g.id for g in self.ws.scan()}:
            return HTTPStatus.NOT_FOUND, {"error": "no such game"}
        j = self.job
        with j.lock:
            if j.running:
                return HTTPStatus.CONFLICT, {"error": "a build is already running"}
            j.running, j.game_id, j.lines, j.result = True, gid, [], None

        def run():
            def log(m):
                with j.lock:
                    j.lines.append(m)
            r = self.ws.build(gid, log=log, check_c=bool(body.get("check_c")), allow_unlisted=bool(body.get("allow_unlisted")))
            with j.lock:
                j.result = r.to_dict()
                j.running = False
        threading.Thread(target=run, daemon=True).start()
        return HTTPStatus.ACCEPTED, {"started": gid}


def make_handler(app: App, port: int):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    index = (UI / "index.html").read_text(encoding="utf-8")

    class H(BaseHTTPRequestHandler):
        server_version = "raspberry-native"

        def log_message(self, *a):  # keep the console quiet
            pass

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline' 'self'; script-src 'unsafe-inline' 'self'; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _guard(self) -> bool:
            if self.headers.get("Host", "") not in hosts:
                self._json(HTTPStatus.FORBIDDEN, {"error": "bad host"})
                return False
            return True

        def _api_ok(self) -> bool:
            if not secrets.compare_digest(self.headers.get("X-RB-Token", ""), app.token):
                self._json(HTTPStatus.FORBIDDEN, {"error": "missing or wrong token"})
                return False
            return True

        def do_GET(self):
            if not self._guard():
                return
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send(200, index.replace("__RB_TOKEN__", app.token).encode(), "text/html; charset=utf-8")
            elif path == "/cover.png" and (ASSETS / "cover.png").is_file():
                self._send(200, (ASSETS / "cover.png").read_bytes(), "image/png")
            elif path == "/mark.svg" and (UI / "mark.svg").is_file():
                self._send(200, (UI / "mark.svg").read_bytes(), "image/svg+xml")
            elif path == "/api/state":
                if self._api_ok():
                    self._json(200, app.state())
            elif path == "/api/job":
                if self._api_ok():
                    q = self.path.split("since=", 1)[1] if "since=" in self.path else "0"
                    self._json(200, app.job.snapshot(int(q) if q.isdigit() else 0))
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._guard() or not self._api_ok():
                return
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._json(415, {"error": "json only"})
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n > MAX_BODY:
                return self._json(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("object expected")
            except ValueError:
                return self._json(400, {"error": "bad json"})
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/settings":
                    self._json(200, app.set_settings(body))
                elif path == "/api/catalog":
                    self._json(200, app.catalog_action(body))
                elif path == "/api/build":
                    code, obj = app.start_build(body)
                    self._json(code, obj)
                else:
                    self._json(404, {"error": "not found"})
            except (SettingsError, ValueError, KeyError) as e:
                self._json(400, {"error": str(e)})

    return H


def make_server(ws: Workspace, port: int = 8765) -> tuple[ThreadingHTTPServer, App]:
    app = App(ws)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    return srv, app


def serve(ws: Workspace, port: int = 8765, open_browser: bool = True) -> int:
    srv, app = make_server(ws, port)
    url = f"http://127.0.0.1:{port}/"
    print(f"raspberry-native menu: {url}   (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
