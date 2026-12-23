"""Your QoreBit on every computer you use.

Chats (with Pinned and its folders), meetings and their reports, the handbook, the decision
history and the employees you made are kept in one private GitHub project of yours,
"qorebit-sync". Each computer brings in what the others saved and adds its own: when QoreBit
starts, every couple of minutes, after each finished task and when it closes.

Projects themselves travel through their own GitHub projects (Save to GitHub). Folder paths
differ between computers, so a project is known by its GitHub address ("gh:owner/name");
one that isn't on GitHub yet is known by the computer it lives on ("pc:<computer>:<path>").
Atlas's own memory of a chat lives with Claude Code on one computer, so a chat continued on
another computer starts Atlas with a recap of what was said.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from .apps import NO_WINDOW
from .chats import repo_of
from .github import projects_dir
from .paths import refresh_path

REPO = "qorebit-sync"
EVERY = 120          # seconds between syncs while QoreBit is open
README = ("# QoreBit sync\n\nYour QoreBit chats, meetings, handbook and decisions, kept private so every computer "
          "you use QoreBit on has them. QoreBit (by Noctera) writes this project by itself: please don't edit it.\n")


def machine(home: Path) -> dict:
    """This computer: a random id (made once) and its name, for "on your other computer"."""
    f = home / "machine.json"
    try:
        me = json.loads(f.read_text(encoding="utf-8"))
        if re.fullmatch(r"[0-9a-f]{8}", me.get("id", "")):
            return me
    except (OSError, ValueError):
        pass
    me = {"id": secrets.token_hex(4), "name": socket.gethostname() or "this computer"}
    try:
        f.write_text(json.dumps(me), encoding="utf-8")
    except OSError:
        pass
    return me


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


class Places:
    """Turns a project folder into a name every computer understands, and back."""

    def __init__(self, home: Path, me: str, folders=lambda: []):
        self.file = home / "sync_places.json"
        self.me, self.folders = me, folders
        self.away: dict[str, str] = _read_json(self.file, {})    # folder path here -> key, for projects not here (yet)
        self.repos: dict[str, str] = {}

    def save(self) -> None:
        try:
            _write(self.file, json.dumps(self.away))
        except OSError:
            pass

    def _repo(self, path: str) -> str:
        if path not in self.repos:
            self.repos[path] = repo_of(path).lower()
        return self.repos[path]

    def key(self, path: str) -> str:
        if not path:
            return ""
        if not Path(path).is_dir() and path in self.away:
            return self.away[path]
        repo = self._repo(path) if Path(path).is_dir() else ""
        return f"gh:{repo}" if repo else f"pc:{self.me}:{path}"

    def path(self, key: str, fresh: bool = False) -> str:
        if not key:
            return ""
        if key.startswith("gh:"):
            repo = key[3:]
            if fresh:
                self.repos.clear()
            mine = list(self.folders())
            root = projects_dir()
            if root.is_dir():
                mine += [str(p) for p in root.iterdir() if p.is_dir()]
            for p in dict.fromkeys(mine):
                if Path(p).is_dir() and self._repo(p) == repo:
                    return p
            p = str(projects_dir() / repo.split("/")[-1])     # where "Get it from GitHub" will put it
        else:
            m, _, p = key[3:].partition(":")
            if m == self.me or Path(p).is_dir():
                return p
        if self.away.get(p) != key:
            self.away[p] = key
            self.save()
        return p

    @staticmethod
    def computer(key: str) -> str:
        return key[3:].partition(":")[0] if key.startswith("pc:") else ""


class Sync:
    def __init__(self, app):
        self.app = app
        self.home: Path = app.home
        self.dir = self.home / "sync"
        self.me = machine(self.home)
        self.places = Places(self.home, self.me["id"], lambda: list(app.settings.get("recent", [])) +
                             [c["project"] for c in app.chats.chats.values()])
        self.lock = threading.Lock()
        self.state = {"state": "off", "message": "", "last": 0, "computers": {}}
        self.wake = threading.Event()
        self.started = False

    # -- settings ---------------------------------------------------------------
    @property
    def account(self) -> str:
        return str(self.app.settings.get("sync_account") or "")

    def snapshot(self) -> dict:
        others = {k: v for k, v in self.state.get("computers", {}).items() if k != self.me["id"]}
        return {**self.state, "account": self.account, "repo": f"{self.account}/{REPO}" if self.account else "",
                "computer": self.me["name"], "others": others}

    def turn_on(self, account: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", account or ""):
            raise ValueError("Pick the GitHub account to keep your QoreBit in.")
        if self.app.github.stays_out(account):
            raise ValueError(f"{account} is kept out of QoreBit. Pick another GitHub account.")
        self.app.settings["sync_account"] = account
        self.app.save()
        self.state.update(state="syncing", message="Getting started…")
        self.soon()
        return self.snapshot()

    def turn_off(self) -> dict:
        self.app.settings["sync_account"] = ""
        self.app.save()
        self.state.update(state="off", message="")
        return self.snapshot()

    # -- running ----------------------------------------------------------------
    def start(self) -> None:
        if self.started:
            return
        self.started = True

        def loop():
            while not self.app.quit_event.is_set():
                if self.account:
                    self.run_once()
                self.wake.wait(EVERY)
                self.wake.clear()
        threading.Thread(target=loop, daemon=True).start()

    def soon(self) -> None:
        self.wake.set()

    def run_once(self) -> bool:
        if not self.account or not self.lock.acquire(blocking=False):
            return False
        try:
            self.state.update(state="syncing")
            self._cycle()
            self.state.update(state="ok", message="", last=time.time())
            return True
        except Exception as e:   # shown in Settings; QoreBit keeps working on this computer
            self.state.update(state="error", message=str(e)[:300])
            return False
        finally:
            self.lock.release()

    # -- GitHub -------------------------------------------------------------------
    def _env(self) -> dict:
        refresh_path()
        gh = shutil.which("gh")
        if not (gh and shutil.which("git")):
            raise RuntimeError("Git and the GitHub app aren't installed yet. Open Save to GitHub to set them up.")
        out = subprocess.run([gh, "auth", "token", "--hostname", "github.com", "--user", self.account],
                             capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        token = out.stdout.strip()
        if out.returncode != 0 or not token:
            raise RuntimeError(f"QoreBit isn't signed in to {self.account} on GitHub on this computer. "
                               "Open Save to GitHub and add that account.")
        return {**os.environ, "GH_TOKEN": token, "GIT_TERMINAL_PROMPT": "0"}

    def _gh(self, env: dict, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
        return subprocess.run([shutil.which("gh") or "gh", *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)

    def _git(self, env: dict, *args: str, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
        gh = (shutil.which("gh") or "gh").replace("\\", "/")
        return subprocess.run([shutil.which("git") or "git", "-c", "credential.helper=",
                               "-c", f"credential.helper=!'{gh}' auth git-credential",
                               "-c", "user.name=QoreBit", "-c", "user.email=qorebit@localhost", *args],
                              cwd=cwd or self.dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)

    def _ensure_copy(self, env: dict) -> None:
        url = f"https://github.com/{self.account}/{REPO}.git"
        if (self.dir / ".git").is_dir():
            now = self._git(env, "remote", "get-url", "origin").stdout.strip()
            if now.lower() == url.lower():
                return
            shutil.rmtree(self.dir, ignore_errors=True)      # another account was picked: start over
        if self._gh(env, "repo", "view", f"{self.account}/{REPO}", "--json", "name").returncode != 0:
            made = self._gh(env, "repo", "create", REPO, "--private",
                            "--description", "QoreBit keeps your chats here so every computer has them (private).")
            if made.returncode != 0 and "already exists" not in (made.stderr or ""):
                raise RuntimeError("Couldn't make your private sync project on GitHub: "
                                   + (made.stderr or made.stdout or "").strip()[:200])
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        got = self._git(env, "clone", url, str(self.dir), cwd=self.home, timeout=300)
        if got.returncode != 0:
            raise RuntimeError("Couldn't download your QoreBit from GitHub: " + (got.stderr or "").strip()[:200])

    def _cycle(self) -> None:
        env = self._env()
        self._ensure_copy(env)
        for _ in range(3):
            if self._git(env, "fetch", "origin", "main", timeout=300).returncode == 0:
                self._git(env, "checkout", "-B", "main", "origin/main")
                self._git(env, "reset", "--hard", "origin/main")
            self.bring_in()
            self.send_out()
            self._git(env, "add", "-A")
            if not self._git(env, "status", "--porcelain").stdout.strip():
                return
            self._git(env, "commit", "-q", "-m", f"QoreBit sync from {self.me['name']}")
            pushed = self._git(env, "push", "origin", "HEAD:main", timeout=300)
            if pushed.returncode == 0:
                return
            if "rejected" not in (pushed.stderr or "") and "fetch first" not in (pushed.stderr or ""):
                raise RuntimeError("Couldn't save to GitHub: " + (pushed.stderr or "").strip()[:200])
        raise RuntimeError("Another computer kept saving at the same moment. QoreBit will try again shortly.")

    # -- what travels ---------------------------------------------------------------
    def bring_in(self) -> None:
        """Adds what the other computers saved to this one."""
        d, app = self.dir, self.app
        computers = _read_json(d / "computers.json", {})
        self.state["computers"] = computers
        self.state["away_projects"] = self.away_projects(computers)
        changed = app.chats.merge(_read_json(d / "chats.json", {}), self.places.path, self.me["id"])
        app.decisions.merge(_read_json(d / "decisions.json", {}), self.places.path)
        app.handbook.merge(_read_json(d / "handbook.json", {}), self.places.path)
        self._meetings_in(d / "meetings")
        self._file_in(d / "custom_agents.toml", app.home / "custom_agents.toml", "custom_agents")
        app.after_sync(changed)

    def away_projects(self, computers: dict) -> list[dict]:
        """Projects you used on your other computers that aren't on this one."""
        out, seen = [], set()
        for cid, c in computers.items():
            if cid == self.me["id"] or not isinstance(c, dict):
                continue
            for pr in c.get("projects") or []:
                key = str(pr.get("key", ""))
                if not key or key in seen:
                    continue
                seen.add(key)
                if Path(self.places.path(key)).is_dir():
                    continue
                out.append({"name": str(pr.get("name", ""))[:80], "computer": str(c.get("name", "")),
                            "repo": key[3:] if key.startswith("gh:") else ""})
        return out[:12]

    def send_out(self) -> None:
        """Writes this computer's QoreBit into the sync copy."""
        d, app, key = self.dir, self.app, self.places.key
        app.chats.stash(app.settings.get("project", ""), app.manager)
        _write(d / "README.md", README)
        _write(d / "chats.json", json.dumps(app.chats.export(key), indent=1, sort_keys=True))
        _write(d / "decisions.json", json.dumps(app.decisions.export(key), indent=1, sort_keys=True))
        _write(d / "handbook.json", json.dumps(app.handbook.export(key), indent=1, sort_keys=True))
        self._meetings_out(d / "meetings")
        self._file_out(app.home / "custom_agents.toml", d / "custom_agents.toml", "custom_agents")
        computers = _read_json(d / "computers.json", {})
        projects = [{"key": key(p), "name": Path(p).name} for p in app.settings.get("recent", []) if Path(p).is_dir()][:12]
        was = computers.get(self.me["id"]) or {}
        if was.get("projects") != projects or was.get("name") != self.me["name"] or time.time() - was.get("seen", 0) > 6 * 3600:
            computers[self.me["id"]] = {"name": self.me["name"], "seen": time.time(), "projects": projects}
            _write(d / "computers.json", json.dumps(computers, indent=1, sort_keys=True))
        self.state["computers"] = computers

    def _meetings_in(self, src: Path) -> None:
        if not src.is_dir():
            return
        mine = self.app.meetings
        for f in src.glob("*/meeting.json"):
            theirs = _read_json(f, None)
            if not (isinstance(theirs, dict) and re.fullmatch(r"[0-9a-f]{10}", str(theirs.get("id", "")))):
                continue
            here = mine.get(theirs["id"])
            if here and (here.get("t") or 0) >= (theirs.get("t") or 0):
                continue
            if mine.current_id == theirs["id"] and self.app.manager.busy:
                continue                                   # it's being held right now; next time
            theirs["project"] = self.places.path(theirs.get("project", ""))
            theirs["session_id"], theirs["log_dir"] = None, None    # Atlas's side of it lives on the other computer
            with mine.lock:
                mine.save(theirs)
                notes = f.parent / "memory.md"
                if notes.exists():
                    shutil.copyfile(notes, mine.notes_path(theirs["id"]))

    def _meetings_out(self, dst: Path) -> None:
        for f in self.app.meetings.dir.glob("*/meeting.json"):
            m = _read_json(f, None)
            if not isinstance(m, dict) or m.get("id") != f.parent.name:
                continue
            m["project"] = self.places.key(m.get("project", ""))
            m["session_id"], m["log_dir"] = None, None
            _write(dst / m["id"] / "meeting.json", json.dumps(m, indent=1, sort_keys=True))
            notes = f.parent / "memory.md"
            if notes.exists():
                shutil.copyfile(notes, dst / m["id"] / "memory.md")

    def _stamps(self) -> dict:
        return _read_json(self.home / "sync_stamps.json", {})

    def _file_in(self, src: Path, dst: Path, name: str) -> None:
        """A whole file that changes rarely: the newer one wins."""
        meta = _read_json(self.dir / "stamps.json", {})
        theirs, mine = float(meta.get(name) or 0), float(self._stamps().get(name) or 0)
        if src.exists() and theirs > mine and (not dst.exists() or dst.stat().st_mtime <= mine + 1):
            shutil.copyfile(src, dst)
            stamps = self._stamps()
            stamps[name] = theirs
            _write(self.home / "sync_stamps.json", json.dumps(stamps))
            os.utime(dst, (theirs, theirs))
            self.app.team_changed()

    def _file_out(self, src: Path, dst: Path, name: str) -> None:
        meta = _read_json(self.dir / "stamps.json", {})
        if not src.exists():
            return
        t = src.stat().st_mtime
        if t > float(meta.get(name) or 0) + 1:
            shutil.copyfile(src, dst)
            meta[name] = t
            _write(self.dir / "stamps.json", json.dumps(meta, indent=1, sort_keys=True))
            stamps = self._stamps()
            stamps[name] = t
            _write(self.home / "sync_stamps.json", json.dumps(stamps))
