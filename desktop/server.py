"""The app's local web server: the window's page and the small JSON API behind it.

It listens on 127.0.0.1 only, and every API call must carry the secret token the
window was opened with, so other programs and web pages can't drive your team.
"""

import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from mixteam import config as cfg

from . import apps
from .manager import Feed, Manager
from .updater import Updater, run_installer_after_exit
from .paths import UI, WINDOWS, data_dir, team_file

EFFORTS = ["low", "medium", "high", "xhigh", "max"]
BROWSE_PS = ("Add-Type -AssemblyName System.Windows.Forms;"
             "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
             "$d.Description = 'Choose the project folder the team will work in';"
             "$d.ShowNewFolderButton = $true;"
             "$f = New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
             "if ($d.ShowDialog($f) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }")


class App:
    def __init__(self, home: Path | None = None):
        self.home = home or data_dir()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings_file = self.home / "settings.json"
        self.settings = {"model": "claude-opus-5-5", "effort": "high", "project": "", "recent": [], "bench": []}
        if self.settings_file.exists():
            try:
                self.settings.update(json.loads(self.settings_file.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        self.team_file = team_file(self.home)
        self.feed = Feed()
        self.manager = Manager(self.feed, self.settings, self.team_file, self.home / "runs")
        self.installer = apps.Installer()
        self.apps_cache: dict | None = None
        self.token = secrets.token_urlsafe(24)
        self.last_ping = time.time()
        self.quit_event = threading.Event()   # set when MixTeam should close (e.g. to update)
        self.window = None                     # the window's process, when MixTeam opened one
        self.updater = Updater(self._install_and_quit)

    def start_update_checks(self) -> None:
        """Checks for a newer version now and every 6 hours."""
        def loop():
            while not self.quit_event.is_set():
                self.updater.check()
                self.quit_event.wait(6 * 3600)
        threading.Thread(target=loop, daemon=True).start()

    def _install_and_quit(self, installer: Path) -> None:
        run_installer_after_exit(installer)
        time.sleep(1)  # let the window show "Installing…"
        self.quit()

    def quit(self) -> None:
        self.manager.stop()
        if self.window is not None and self.window.poll() is None:
            self.window.terminate()
        self.quit_event.set()

    def save(self) -> None:
        self.settings_file.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")

    # -- views --------------------------------------------------------------------
    def team(self) -> dict:
        try:
            conf = cfg.load(self.team_file)
        except Exception as e:
            return {"error": f"team.toml has a problem: {e}", "employees": [], "skipped": []}
        bench = set(self.settings.get("bench", []))
        employees = [{"name": s.name, "nickname": s.display, "title": s.title, "personality": s.personality,
                      "look": s.look, "about": s.about, "cost": s.cost, "plan": s.plan,
                      "app": s.cli[0] if s.cli else (s.provider.name if s.provider else ""),
                      "read_only": s.read_only, "on_break": s.name in bench} for s in conf.workers]
        employees.sort(key=lambda e: e["on_break"])  # keeps cheapest-first within each group
        return {"employees": employees, "skipped": conf.skipped, "file": str(self.team_file),
                "manager": cfg.personas().get("manager", {})}

    def state(self) -> dict:
        if self.apps_cache is None:
            self.apps_cache = apps.all_status()
        return {"settings": self.settings, "efforts": EFFORTS, "busy": self.manager.busy,
                "team": self.team(), "apps": self.apps_cache, "installs": self.installer.snapshot(),
                "windows": WINDOWS, "data_dir": str(self.home), "update": self.updater.snapshot()}

    # -- actions ------------------------------------------------------------------
    def set_project(self, path: str) -> dict:
        folder = Path(os.path.expandvars(os.path.expanduser(path.strip().strip('"')))).resolve()
        if not folder.is_dir():
            raise ValueError(f"{folder} isn't a folder.")
        if self.manager.busy:
            raise ValueError("Wait for the manager to finish (or press Stop) before switching projects.")
        if self.settings.get("project") and str(folder) != self.settings["project"]:  # new project, new chat
            self.manager.new_chat()
        self.settings["project"] = str(folder)
        self.settings["recent"] = [str(folder)] + [r for r in self.settings.get("recent", []) if r != str(folder)][:7]
        self.save()
        return {"project": str(folder)}

    def browse(self) -> dict:
        if not WINDOWS:
            return {"path": None, "message": "Type or paste the folder path."}
        out = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", BROWSE_PS], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", creationflags=apps.NO_WINDOW)
        return {"path": out.stdout.strip() or None}

    def open_path(self, what: str) -> dict:
        target = {"team": self.team_file, "project": self.settings.get("project"),
                  "logs": self.home / "runs", "data": self.home}.get(what)
        if not target:
            raise ValueError("Nothing to open.")
        target = Path(target)
        if what == "logs":
            target.mkdir(parents=True, exist_ok=True)
        if WINDOWS:
            if what == "team":
                subprocess.Popen(["notepad.exe", str(target)])
            else:
                os.startfile(str(target))  # noqa: S606 - opens Explorer on our own folder
            return {"opened": str(target)}
        return {"opened": None, "path": str(target)}

    def post(self, path: str, body: dict) -> dict:
        if path == "/api/chat":
            text = str(body.get("text", "")).strip()
            if not text:
                raise ValueError("Type a message first.")
            self.manager.send(text)
            return {"ok": True}
        if path == "/api/stop":
            self.manager.stop()
            return {"ok": True}
        if path == "/api/new":
            self.manager.new_chat()
            return {"ok": True}
        if path == "/api/project":
            return self.set_project(str(body.get("path", "")))
        if path == "/api/browse":
            return self.browse()
        if path == "/api/settings":
            if body.get("effort") in EFFORTS:
                self.settings["effort"] = body["effort"]
            self.save()
            return {"settings": self.settings}
        if path == "/api/apps/refresh":
            self.apps_cache = apps.all_status()
            return {"apps": self.apps_cache}
        if path == "/api/apps/install":
            name = str(body.get("app"))
            if name not in apps.APPS:
                raise ValueError("Unknown app.")
            self.installer.start(name)
            return {"ok": True}
        if path == "/api/apps/signin":
            name = str(body.get("app"))
            if name not in apps.APPS:
                raise ValueError("Unknown app.")
            return {"message": apps.sign_in(name)}
        if path == "/api/open":
            return self.open_path(str(body.get("what")))
        if path == "/api/bench":
            name, bench = str(body.get("name", "")), set(self.settings.get("bench", []))
            bench.add(name) if body.get("on_break") else bench.discard(name)
            self.settings["bench"] = sorted(bench)
            self.save()
            return {"team": self.team()}
        if path == "/api/update/check":
            return {"update": self.updater.check()}
        if path == "/api/update/install":
            self.updater.install()
            return {"update": self.updater.snapshot()}
        if path == "/api/ping":
            return {"ok": True}
        raise LookupError(path)


def make_server(app: App, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, code: int, data: dict) -> None:
            self.send(code, json.dumps(data).encode("utf-8"))

        def allowed(self) -> bool:
            host = self.headers.get("Host", "")
            port_ = self.server.server_address[1]
            if host not in (f"127.0.0.1:{port_}", f"localhost:{port_}"):  # blocks DNS-rebinding pages
                return False
            return secrets.compare_digest(self.headers.get("X-Token", ""), app.token)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                return self.send(200, (UI / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/faces.js":
                return self.send(200, (UI / "faces.js").read_bytes(), "text/javascript; charset=utf-8")
            if url.path == "/icon.svg":
                return self.send(200, (UI / "icon.svg").read_bytes(), "image/svg+xml")
            if not self.allowed():
                return self.json(403, {"error": "forbidden"})
            app.last_ping = time.time()
            try:
                if url.path == "/api/state":
                    return self.json(200, app.state())
                if url.path == "/api/events":
                    since = int(parse_qs(url.query).get("since", ["0"])[0])
                    return self.json(200, {"events": app.feed.since(since), "busy": app.manager.busy,
                                           "installs": app.installer.snapshot(),
                                           "update": app.updater.snapshot()})
            except Exception as e:
                return self.json(500, {"error": f"{type(e).__name__}: {e}"})
            return self.json(404, {"error": "not found"})

        def do_POST(self):
            if not self.allowed():
                return self.json(403, {"error": "forbidden"})
            app.last_ping = time.time()
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 2_000_000)
                body = json.loads(self.rfile.read(length) or b"{}")
                return self.json(200, app.post(urlparse(self.path).path, body))
            except LookupError:
                return self.json(404, {"error": "not found"})
            except (ValueError, RuntimeError) as e:
                return self.json(400, {"error": str(e)})
            except Exception as e:
                return self.json(500, {"error": f"{type(e).__name__}: {e}"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve_in_background(app: App, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = make_server(app, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/#{app.token}"
