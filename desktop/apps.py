"""The AI apps the team runs on: is each installed and signed in, and installing / signing in."""

import json
import shutil
import subprocess
import threading

from .paths import WINDOWS, refresh_path

NO_WINDOW = 0x08000000 if WINDOWS else 0          # CREATE_NO_WINDOW
NEW_CONSOLE = 0x00000010 if WINDOWS else 0        # CREATE_NEW_CONSOLE

APPS = {
    "claude": {"title": "Claude Code", "plan": "Claude plan (Pro or Max)", "required": True,
               "about": "Runs the manager (Opus) and the Claude employees (Haiku, Sonnet, Opus)."},
    "codex": {"title": "Codex", "plan": "ChatGPT plan (Plus or Pro)", "required": False,
              "about": "Runs the GPT employees (Light to Extra High thinking)."},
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


def install_steps(name: str) -> list[list[str]]:
    """The commands that install an app, in order (each is one process)."""
    if name == "claude":
        if WINDOWS:
            return [["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                     "irm https://claude.ai/install.ps1 | iex"]]
        return [["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]]
    if name == "codex":
        steps = []
        if not shutil.which("npm"):
            if not WINDOWS:
                raise RuntimeError("Install Node.js first (https://nodejs.org), then try again.")
            steps.append(["winget", "install", "-e", "--id", "OpenJS.NodeJS.LTS",
                          "--accept-source-agreements", "--accept-package-agreements"])
        steps.append(["npm", "install", "-g", "@openai/codex"])
        return steps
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
                self._log(name, f"\nInstalled, but {name} is not found yet. Restart MixTeam and check again.\n")
        except Exception as e:
            self._log(name, f"\n{e}\n")
            state = "failed"
        with self.lock:
            self.jobs[name]["state"] = state

    def snapshot(self) -> dict:
        with self.lock:
            return {k: dict(v) for k, v in self.jobs.items()}


def sign_in(name: str) -> str:
    """Opens the app's sign-in in its own window (it opens the browser). Returns a message."""
    refresh_path()
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"{APPS[name]['title']} is not installed yet.")
    args = [exe, "auth", "login"] if name == "claude" else [exe, "login"]
    if WINDOWS:
        subprocess.Popen(args, creationflags=NEW_CONSOLE)
        return "A sign-in window opened. Finish signing in in your browser, then press Check again."
    for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
        if shutil.which(term):
            subprocess.Popen([term, "-e", *args])
            return "A terminal opened for signing in. Finish in your browser, then press Check again."
    return f"Open a terminal and run: {' '.join([name, *args[1:]])}"
