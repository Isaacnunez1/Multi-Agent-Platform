"""In-app updates: find a newer release on GitHub, download its installer, install, reopen.

The installed app knows its version from app/VERSION (written when the installer is built).
A newer release's installer is downloaded, checked against the SHA-256 that GitHub publishes
for it, then run silently after QoreBit closes; the installer reopens QoreBit when it's done.
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .paths import ROOT, WINDOWS

REPO = "Isaacnunez1/Multi-Agent-Platform"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"


def latest_url() -> str:
    return os.environ.get("QOREBIT_UPDATE_URL") or f"https://api.github.com/repos/{REPO}/releases/latest"


def current_version() -> str:
    f = ROOT / "VERSION"
    return f.read_text(encoding="utf-8").strip() if f.exists() else ""


def parse(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def fetch(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": "QoreBit-updater",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


class Updater:
    def __init__(self, on_ready_to_install=None, home: Path | None = None):
        self.on_ready_to_install = on_ready_to_install  # called with the installer path
        self.home = home
        self.lock = threading.Lock()
        self.info = {"current": current_version(), "latest": "", "available": False, "notes": "",
                     "page": RELEASES_PAGE, "state": "idle", "error": "", "progress": 0, "checked": 0,
                     "last": pending_result(home, current_version()) if home else {}}
        self.asset: dict | None = None

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.info)

    def _set(self, **fields) -> None:
        with self.lock:
            self.info.update(fields)

    def check(self) -> dict:
        if self.info["state"] in ("downloading", "installing"):
            return self.snapshot()
        if not self.info["current"]:
            self._set(state="idle", error="Running from source code: update with git pull instead.",
                      checked=time.time())
            return self.snapshot()
        self._set(state="checking", error="")
        try:
            with fetch(latest_url()) as r:
                release = json.loads(r.read())
            tag = str(release.get("tag_name", ""))
            asset = next((a for a in release.get("assets", [])
                          if a.get("name", "").startswith("QoreBit-Setup") and a["name"].endswith(".exe")), None)
            newer = bool(tag) and parse(tag) > parse(self.info["current"])
            self.asset = asset
            self._set(state="idle", latest=tag.lstrip("v"), available=bool(newer and asset),
                      notes=str(release.get("body") or "")[:2000], page=release.get("html_url") or RELEASES_PAGE,
                      checked=time.time())
        except Exception as e:
            self._set(state="idle", error=f"Couldn't check for updates: {type(e).__name__}: {e}"[:300],
                      checked=time.time())
        return self.snapshot()

    def install(self) -> None:
        with self.lock:
            if self.info["state"] in ("downloading", "installing"):
                return
            if not (self.info["available"] and self.asset):
                raise ValueError("No update to install. Check for updates first.")
            if not WINDOWS:
                raise ValueError(f"Updates install on Windows only. Get it from {self.info['page']}")
            self.info.update(state="downloading", progress=0, error="")
        threading.Thread(target=self._install, daemon=True).start()

    def _install(self) -> None:
        asset = self.asset
        try:
            folder = Path(tempfile.mkdtemp(prefix="qorebit-update-"))
            target = folder / asset["name"]
            digest = hashlib.sha256()
            total, done = int(asset.get("size") or 0), 0
            with fetch(asset["browser_download_url"], timeout=60) as r, target.open("wb") as f:
                while chunk := r.read(1 << 16):
                    f.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if total:
                        self._set(progress=min(99, done * 100 // total))
            expected = str(asset.get("digest") or "")
            if total and done != total:
                raise RuntimeError("the download was incomplete")
            if expected.startswith("sha256:") and expected.split(":", 1)[1].lower() != digest.hexdigest():
                raise RuntimeError("the download doesn't match the checksum GitHub published for it")
            if target.read_bytes()[:2] != b"MZ":
                raise RuntimeError("the download isn't a Windows program")
            self._set(state="installing", progress=100)
            if self.home:
                note_pending(self.home, self.info["current"], self.info["latest"], self.home / "update.log")
            if self.on_ready_to_install:
                self.on_ready_to_install(target)
        except Exception as e:
            self._set(state="error", error=f"Update failed: {e}"[:300])


APP_ID = "{8F1B6C2E-4C1D-4E7A-9B1E-6C2D9A7E5F31}"
INSTALLER_FLAGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS"]


def installer_command(installer: Path, log: Path) -> list[str]:
    return [str(installer), *INSTALLER_FLAGS, f"/LOG={log}"]


def run_installer_after_exit(installer: Path, log: Path) -> None:
    """Starts the installer right away, as a process of its own (not a child of QoreBit, and with
    no PowerShell in between). The installer waits for QoreBit to close, closes anything of
    QoreBit's still running, replaces the files and opens QoreBit again."""
    subprocess.Popen(installer_command(installer, log), cwd=str(installer.parent),
                     creationflags=0x00000008 | 0x00000200 | 0x01000000,  # detached, new group, breakaway
                     close_fds=True)


def note_pending(home: Path, current: str, latest: str, log: Path) -> None:
    (home / "update.json").write_text(json.dumps({"from": current, "to": latest, "log": str(log),
                                                  "at": time.time()}), encoding="utf-8")


def pending_result(home: Path, current: str) -> dict:
    """After an update: {"updated": "0.1.8"} if it worked, {"failed": ..., "log": tail} if not."""
    f = home / "update.json"
    if not f.exists():
        return {}
    try:
        info = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    try:
        f.unlink()
    except OSError:
        pass
    if not info.get("to") or not current:
        return {}
    if parse(current) >= parse(info["to"]):
        return {"updated": current}
    tail = ""
    try:
        tail = "\n".join(Path(info.get("log", "")).read_text(encoding="utf-8", errors="replace").splitlines()[-12:])
    except OSError:
        pass
    return {"failed": info["to"], "log": tail}
