"""The AI apps the team runs on: is each installed and signed in, and installing / signing in."""

import json
import os
import shutil
import subprocess
import threading

from pathlib import Path

from .paths import WINDOWS, refresh_path

NO_WINDOW = 0x08000000 if WINDOWS else 0          # CREATE_NO_WINDOW
NEW_CONSOLE = 0x00000010 if WINDOWS else 0        # CREATE_NEW_CONSOLE

# Every AI the team can hire. "who" are the employees each one brings (see team.toml).
APPS = {
    "claude": {"title": "Claude", "app": "Claude Code", "company": "Anthropic", "required": True,
               "plan": "Claude Pro or Max", "price": "Paid plan",
               "who": "Your manager, plus Pip, Dot, Sunny and Oscar",
               "about": "Runs your manager and the Claude employees."},
    "codex": {"title": "ChatGPT", "app": "Codex", "company": "OpenAI", "required": False,
              "plan": "ChatGPT Plus or Pro", "price": "Paid plan",
              "who": "Lumi, Milo, Hana and Sage",
              "about": "Four GPT employees, from quick fixes to deep thinking. They can also run your tests."},
    "gemini": {"title": "Gemini", "app": "Gemini CLI", "company": "Google", "required": False,
               "plan": "Google account", "price": "Free to start",
               "who": "Gem, a careful reviewer",
               "about": "A second pair of eyes from a different AI family. Reviews work and spots what others missed."},
    "grok": {"title": "Grok", "app": "Grok Build", "company": "xAI", "required": False,
             "plan": "Grok or X account", "price": "Free or paid",
             "who": "Rocco, an engineer",
             "about": "Another engineer from a different AI family, for features and fixes."},
    "muse": {"title": "Muse", "app": "Muse Code", "company": "Meta", "required": False,
             "plan": "Meta account", "price": "Free or paid",
             "who": "Mia, the idea person",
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


def status(name: str) -> dict:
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
    return info


def all_status() -> dict:
    refresh_path()
    results = {}
    threads = [threading.Thread(target=lambda n=n: results.__setitem__(n, status(n))) for n in APPS]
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


# What opens each app's sign-in. Gemini CLI signs in from its own first screen:
# choose "Sign in with Google" there.
SIGN_IN = {"claude": ["auth", "login"], "codex": ["login"], "gemini": [], "grok": ["login"], "muse": ["login"]}


def sign_in(name: str) -> str:
    """Opens the app's sign-in in its own window (it opens the browser). Returns a message."""
    refresh_path()
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"{APPS[name]['app']} is not installed yet.")
    args = SIGN_IN.get(name, ["login"])
    args = [exe, *args]
    hint = " In the window that opens, choose \"Sign in with Google\"." if name == "gemini" else ""
    if WINDOWS:
        subprocess.Popen(args, creationflags=NEW_CONSOLE)
        return "A sign-in window opened." + hint + " Finish signing in in your browser, then come back here."
    for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
        if shutil.which(term):
            subprocess.Popen([term, "-e", *args])
            return "A terminal opened for signing in. Finish in your browser, then press Check again."
    return f"Open a terminal and run: {' '.join([name, *args[1:]])}"
