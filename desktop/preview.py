"""Live preview: see what the team is building while they build it.

A plain website (an index.html somewhere sensible) is shown straight from the project folder.
An app with a dev server (npm run dev / start, Streamlit, Flask…) is started hidden and its
local address shown instead.
"""

import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .apps import NO_WINDOW
from .manager import kill_tree
from .paths import WINDOWS, refresh_path

STATIC_DIRS = ("", "public", "dist", "build", "docs", "site", "www", "src")
URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):\d+[^\s'\"\x1b]*")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def find_page(project: Path) -> str:
    """Path (relative to the project) of the page to show, or ""."""
    for d in STATIC_DIRS:
        f = project / d / "index.html"
        if f.is_file():
            return f"{d}/index.html" if d else "index.html"
    pages = sorted(project.glob("*.html"))
    return pages[0].name if pages else ""


def find_runner(project: Path) -> tuple[list[str], str] | None:
    """How to start this project's own preview server, and a plain description of it."""
    pkg = project / "package.json"
    if pkg.is_file():
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        npm = shutil.which("npm")
        for name in ("dev", "start", "serve", "preview"):
            if name in scripts and npm:
                return [npm, "run", name], f"npm run {name}"
    for name in ("streamlit_app.py", "app.py", "main.py", "dashboard.py"):
        f = project / name
        if f.is_file() and "streamlit" in f.read_text(encoding="utf-8", errors="ignore"):
            py = shutil.which("python") or shutil.which("python3")
            if py:
                return [py, "-m", "streamlit", "run", name, "--server.headless", "true"], f"streamlit run {name}"
    for name in ("app.py", "main.py", "server.py", "run.py"):
        f = project / name
        if f.is_file() and re.search(r"\b(Flask|FastAPI|app\.run\(|uvicorn)", f.read_text(encoding="utf-8", errors="ignore")):
            py = shutil.which("python") or shutil.which("python3")
            if py:
                return [py, name], f"python {name}"
    return None


class Preview:
    def __init__(self):
        self.key = secrets.token_urlsafe(16)
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.state = {"state": "idle", "url": "", "log": "", "what": "", "project": ""}

    def info(self, project: str) -> dict:
        folder = Path(project or "")
        if not folder.is_dir():
            return {"kind": "none"}
        with self.lock:
            run = dict(self.state)
        if run["project"] == project and run["state"] in ("starting", "running"):
            return {"kind": "server", **{k: run[k] for k in ("state", "url", "what")}, "log": run["log"][-1500:]}
        runner = find_runner(folder)
        page = find_page(folder)
        if page and not (runner and (folder / "package.json").is_file()):
            return {"kind": "static", "url": f"/preview/{self.key}/{page}", "page": page,
                    "can_run": bool(runner), "what": runner[1] if runner else ""}
        if runner:
            return {"kind": "server", "state": "stopped", "url": "", "what": runner[1],
                    "error": run["log"][-800:] if run["project"] == project and run["state"] == "failed" else ""}
        return {"kind": "none"}

    def file(self, project: str, key: str, rel: str) -> tuple[bytes, str] | None:
        """A file of the project, for the preview window (only with the right key, only inside the project)."""
        if not (project and secrets.compare_digest(key, self.key)):
            return None
        root = Path(project).resolve()
        f = (root / rel).resolve()
        if f.is_dir():
            f = f / "index.html"
        if root not in f.parents or not f.is_file() or ".git" in f.relative_to(root).parts:
            return None
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return f.read_bytes(), ctype

    def start(self, project: str) -> None:
        folder = Path(project or "")
        runner = find_runner(folder) if folder.is_dir() else None
        if not runner:
            raise ValueError("This project doesn't have an app to start.")
        self.stop()
        with self.lock:
            self.state = {"state": "starting", "url": "", "log": "", "what": runner[1], "project": project}
        threading.Thread(target=self._run, args=(folder, runner[0]), daemon=True).start()

    def _run(self, folder: Path, cmd: list[str]) -> None:
        refresh_path()
        try:
            if cmd[1:2] == ["run"] and not (folder / "node_modules").is_dir():
                self._log("Getting what the app needs (npm install)…\n")
                out = subprocess.run([cmd[0], "install"], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=900, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
                self._log(out.stdout[-2000:] + out.stderr[-2000:])
            env = dict(os.environ, BROWSER="none", FORCE_COLOR="0", NO_COLOR="1", PYTHONUNBUFFERED="1")
            proc = self.proc = subprocess.Popen(cmd, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                                         stdin=subprocess.DEVNULL, env=env, start_new_session=not WINDOWS)
        except (OSError, subprocess.TimeoutExpired) as e:
            with self.lock:
                self.state.update(state="failed", log=self.state["log"] + f"\nCouldn't start it: {e}")
            return
        deadline = time.time() + 180
        for line in proc.stdout:
            line = ANSI.sub("", line)
            self._log(line)
            m = URL.search(line)
            with self.lock:
                if m and self.state["state"] == "starting":
                    self.state.update(state="running", url=m.group(0).replace("0.0.0.0", "localhost").rstrip("/.,)") + "/")
            if time.time() > deadline and self.state["state"] == "starting":
                break
        code = proc.poll()
        with self.lock:
            if self.state["state"] != "stopped":
                self.state["state"] = "failed" if self.state["state"] == "starting" or code not in (None, 0) else "stopped"

    def _log(self, text: str) -> None:
        with self.lock:
            self.state["log"] = (self.state["log"] + text)[-8000:]

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            kill_tree(proc)
        with self.lock:
            if self.state["state"] in ("starting", "running"):
                self.state["state"] = "stopped"
