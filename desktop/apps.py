"""The AI apps the team runs on: is each installed and signed in, and installing / signing in."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser

from pathlib import Path

from .paths import WINDOWS, refresh_path

NO_WINDOW = 0x08000000 if WINDOWS else 0          # CREATE_NO_WINDOW
NEW_CONSOLE = 0x00000010 if WINDOWS else 0        # CREATE_NEW_CONSOLE

# Every AI the team can hire. "who" are the employees each one brings (see team.toml).
APPS = {
    "claude": {"title": "Claude", "app": "Claude Code", "company": "Anthropic", "required": True,
               "plan": "Claude Pro or Max", "price": "Paid plan",
               "who": "Your manager, plus Daniel, Margaret, Claire, Oscar and Orion",
               "about": "Runs your manager and the Claude employees."},
    "codex": {"title": "ChatGPT", "app": "Codex", "company": "OpenAI", "required": False,
              "plan": "ChatGPT Plus or Pro", "price": "Paid plan",
              "who": "Emily, Marcus, Victoria and Eleanor",
              "about": "Four GPT employees, from quick fixes to deep thinking. They can also run your tests."},
    "gemini": {"title": "Gemini", "app": "Gemini CLI", "company": "Google", "required": False,
               "plan": "Google account", "price": "Free to start",
               "who": "Diana, a code review lead",
               "about": "A second pair of eyes from a different AI family. Reviews work and spots what others missed."},
    "grok": {"title": "Grok", "app": "Grok Build", "company": "xAI", "required": False,
             "plan": "Grok or X account", "price": "Free or paid",
             "who": "Vincent, a senior engineer",
             "about": "Another engineer from a different AI family, for features and fixes."},
    "muse": {"title": "Muse", "app": "Muse Code", "company": "Meta", "required": False,
             "plan": "Meta account", "price": "Free or paid",
             "who": "Catherine, a strategy lead",
             "about": "Brainstorms approaches and edge cases before the team builds."},
}


def run(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def claude_logged_in(output: str) -> bool | None:
    """Reads `claude auth status --json`, tolerating extra lines (update notices, warnings)."""
    start, end = output.find("{"), output.rfind("}")
    if start != -1 and end > start:
        try:
            return bool(json.loads(output[start:end + 1]).get("loggedIn"))
        except json.JSONDecodeError:
            pass
    low = output.lower()
    if "not logged in" in low or "not signed in" in low:
        return False
    if "login method" in low or "logged in" in low:
        return True
    return None


def signed_in(name: str, exe: str) -> bool | None:
    """True or False, or None when the app's answer couldn't be read."""
    try:
        if name == "claude":
            out = run([exe, "auth", "status", "--json"])
            answer = claude_logged_in((out.stdout or "") + "\n" + (out.stderr or ""))
            if answer is None:
                out = run([exe, "auth", "status", "--text"])
                answer = claude_logged_in((out.stdout or "") + "\n" + (out.stderr or ""))
            return answer
        if name == "codex":
            return run([exe, "login", "status"]).returncode == 0
        home = Path.home()
        if name == "gemini":   # Gemini CLI keeps a Google sign-in here
            return (home / ".gemini" / "oauth_creds.json").exists() or bool(os.environ.get("GEMINI_API_KEY"))
        if name == "grok":
            return True if (home / ".grok" / "auth.json").exists() else None
    except Exception:
        return None
    return None


def status(name: str, done: set | frozenset = frozenset()) -> dict:
    exe = shutil.which(name)
    info = {"name": name, **APPS[name], "installed": bool(exe), "version": "", "signed_in": False}
    if not exe:
        return info
    try:
        out = run([exe, "--version"])
        info["version"] = ((out.stdout or out.stderr).strip().splitlines() or [""])[0][:80]
    except Exception as e:
        info["version"] = f"(version check failed: {type(e).__name__})"
    info["signed_in"] = signed_in(name, exe)
    if info["signed_in"] is None and name not in ("claude", "codex"):
        # These apps can't be asked: a sign-in that finished in QoreBit counts.
        info["signed_in"] = name in done
    return info


def all_status(done: set | frozenset = frozenset()) -> dict:
    refresh_path()
    results = {}
    threads = [threading.Thread(target=lambda n=n: results.__setitem__(n, status(n, done))) for n in APPS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return {n: results[n] for n in APPS}


def npm_steps(package: str) -> list[list[str]]:
    steps = []
    if not shutil.which("npm"):
        if not WINDOWS:
            raise RuntimeError("Install Node.js first (https://nodejs.org), then try again.")
        steps.append(["winget", "install", "-e", "--id", "OpenJS.NodeJS.LTS",
                      "--accept-source-agreements", "--accept-package-agreements"])
    return steps + [["npm", "install", "-g", package]]


def script_steps(ps1: str, sh: str) -> list[list[str]]:
    if WINDOWS:
        return [["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f"irm {ps1} | iex"]]
    return [["bash", "-c", f"curl -fsSL {sh} | bash"]]


def install_steps(name: str) -> list[list[str]]:
    """The commands that install an app, in order (each is one process)."""
    if name == "claude":
        return script_steps("https://claude.ai/install.ps1", "https://claude.ai/install.sh")
    if name == "codex":
        return npm_steps("@openai/codex")
    if name == "gemini":
        return npm_steps("@google/gemini-cli")
    if name == "grok":
        return npm_steps("@xai-official/grok")
    if name == "muse":
        return script_steps("https://dev.meta.ai/install.ps1", "https://dev.meta.ai/install.sh")
    raise ValueError(f"Unknown app {name!r}")


class Installer:
    """Runs installs in the background and keeps their output for the setup screen."""

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, name: str) -> None:
        with self.lock:
            if self.jobs.get(name, {}).get("state") == "running":
                return
            self.jobs[name] = {"state": "running", "log": ""}
        threading.Thread(target=self._run, args=(name,), daemon=True).start()

    def _log(self, name: str, text: str) -> None:
        with self.lock:
            job = self.jobs[name]
            job["log"] = (job["log"] + text)[-6000:]

    def _run(self, name: str) -> None:
        try:
            for step in install_steps(name):
                refresh_path()
                exe = shutil.which(step[0])
                if not exe:
                    raise RuntimeError(f"{step[0]} was not found on this computer.")
                self._log(name, f"> {' '.join(step)}\n")
                proc = subprocess.Popen([exe, *step[1:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                        errors="replace", creationflags=NO_WINDOW)
                for line in proc.stdout:
                    self._log(name, line)
                if proc.wait() != 0:
                    raise RuntimeError(f"`{' '.join(step)}` failed with code {proc.returncode}.")
            refresh_path()
            state = "done" if shutil.which(name) else "failed"
            if state == "failed":
                self._log(name, f"\nInstalled, but {name} is not found yet. Close QoreBit, open it again, and check again.\n")
        except Exception as e:
            self._log(name, f"\n{e}\n")
            state = "failed"
        with self.lock:
            self.jobs[name]["state"] = state

    def snapshot(self) -> dict:
        with self.lock:
            return {k: dict(v) for k, v in self.jobs.items()}


# The command that signs each app in. All of them run hidden: QoreBit answers their yes/no
# questions, shows any one-time code in its own window, and the browser opens for the sign-in.
SIGN_IN = {"claude": ["auth", "login"], "codex": ["login"], "grok": ["login", "--oauth"], "muse": ["login"],
           # Gemini CLI has no login command: a first question signs in with Google, then exits.
           "gemini": ["-p", "Reply with just the word OK."]}
# Apps that only print the sign-in address: QoreBit opens it in the browser for them.
OPENS_URL_ITSELF = {"github"}

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
CODE = re.compile(r"code[^A-Za-z0-9]{0,20}([A-Z0-9]{4}-[A-Z0-9]{4,5})")
URL = re.compile(r"https://[^\s'\"<>)]+")
YES_NO = re.compile(r"(\[\s*[yY]\s*/\s*[nN]\s*\]|\(\s*[yY]\s*/\s*[nN]\s*\)|do you want to continue\??\s*$)", re.I)
ENTER = re.compile(r"press enter", re.I)
PASTE = re.compile(r"paste (the |your )?(authorization )?code", re.I)


def prepare_gemini() -> None:
    """Tells Gemini CLI to sign in with a Google account (its free option), unless it's set already."""
    f = Path.home() / ".gemini" / "settings.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, json.JSONDecodeError):
        return
    auth = data.setdefault("security", {}).setdefault("auth", {})
    if not auth.get("selectedType") and not data.get("selectedAuthType"):
        auth["selectedType"] = "oauth-personal"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=2), encoding="utf-8")


class SignIns:
    """Runs sign-ins hidden in the background and keeps what the window needs to show:
    the one-time code (if any), the sign-in address, and whether it worked."""

    def __init__(self, home: Path | None = None):
        self.jobs: dict[str, dict] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.lock = threading.Lock()
        self.file = (home / "signed_in.json") if home else None
        try:
            self.done: set[str] = set(json.loads(self.file.read_text(encoding="utf-8"))) if self.file and self.file.exists() else set()
        except (OSError, json.JSONDecodeError):
            self.done = set()

    def remember(self, name: str) -> None:
        self.done.add(name)
        if self.file:
            try:
                self.file.write_text(json.dumps(sorted(self.done)), encoding="utf-8")
            except OSError:
                pass

    def snapshot(self) -> dict:
        with self.lock:
            return {k: {kk: vv for kk, vv in v.items() if kk != "log"} | {"log": v["log"][-1500:]}
                    for k, v in self.jobs.items()}

    def start(self, name: str, args: list[str], title: str, cwd: Path | None = None, after=None) -> None:
        """after: called once the sign-in worked; returns what's wrong with it, or "" when all is well."""
        self.cancel(name)
        with self.lock:
            self.jobs[name] = {"state": "running", "title": title, "code": "", "url": "", "log": "",
                               "needs_code": False, "started": time.time()}
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW, cwd=str(cwd) if cwd else None,
                                env=dict(os.environ, NO_COLOR="1", FORCE_COLOR="0"))
        self.procs[name] = proc
        threading.Thread(target=self._read, args=(name, proc, after), daemon=True).start()

    def send(self, name: str, text: str) -> None:
        proc = self.procs.get(name)
        if not proc or proc.poll() is not None:
            raise ValueError("That sign-in isn't waiting for anything.")
        proc.stdin.write((text.strip() + "\n").encode())
        proc.stdin.flush()
        with self.lock:
            self.jobs[name]["needs_code"] = False

    def cancel(self, name: str) -> None:
        proc = self.procs.pop(name, None)
        if proc and proc.poll() is None:
            proc.kill()
        with self.lock:
            if self.jobs.get(name, {}).get("state") == "running":
                self.jobs[name]["state"] = "cancelled"

    def _answer(self, proc: subprocess.Popen, text: str) -> None:
        try:
            proc.stdin.write(text.encode())
            proc.stdin.flush()
        except OSError:
            pass

    def _read(self, name: str, proc: subprocess.Popen, after=None) -> None:
        text, answered = "", 0
        deadline = time.time() + 900
        while True:
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(1)
            if not chunk:
                break
            text += ANSI.sub("", chunk.decode("utf-8", errors="replace"))
            new = text[answered:]
            with self.lock:
                job = self.jobs[name]
                job["log"] = text[-6000:]
                if not job["code"] and (m := CODE.search(text)):
                    job["code"] = m.group(1)
                urls = [u.rstrip(".,") for u in URL.findall(text) if "localhost" not in u and "127.0.0.1" not in u]
                first_url = not job["url"] and urls
                if urls:
                    job["url"] = urls[0]
                if PASTE.search(new):
                    job["needs_code"] = True
            if first_url and name in OPENS_URL_ITSELF:
                webbrowser.open(urls[0])
            tail = new.rstrip()[-200:]
            if YES_NO.search(tail):
                self._answer(proc, "y\n")
                answered = len(text)
            elif ENTER.search(tail):
                self._answer(proc, "\n")
                answered = len(text)
            if time.time() > deadline:
                proc.kill()
                break
        code, problem = proc.wait(), ""
        if code == 0 and after:
            try:
                problem = after() or ""
            except Exception as e:
                problem = str(e)[:300] or type(e).__name__
        ok = code == 0 and not problem
        with self.lock:
            job = self.jobs[name]
            if job["state"] == "running":
                job["state"] = "done" if ok else "failed"
                job["exit"], job["message"] = code, problem
        if ok:
            self.remember(name)


def sign_in(name: str, signins: "SignIns", cwd: Path | None = None) -> str:
    """Starts an app's sign-in, hidden. The browser opens for it."""
    refresh_path()
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"{APPS[name]['app']} is not installed yet.")
    if name == "gemini":
        prepare_gemini()
    signins.start(name, [exe, *SIGN_IN.get(name, ["login"])], APPS[name]["title"], cwd)
    return f"Your browser will open: sign in to {APPS[name]['title']} there, then come back."
