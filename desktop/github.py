"""Saving projects to GitHub, in plain steps: get the tools, sign in, connect, save.

Uses Git and the GitHub app for the command line (gh). Signing in happens in the browser
on github.com; QoreBit never sees a password or a key. Projects are created private.
The sign-in is QoreBit's own, apart from the account this computer uses (see qoreteam/apart.py).
"""

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from qoreteam import apart

from .apps import NO_WINDOW, run
from .paths import WINDOWS, refresh_path

GITIGNORE = """# Added by QoreBit so private or bulky files aren't saved to GitHub.
.env
.env.*
*.key
*.pem
secrets*
node_modules/
__pycache__/
*.pyc
.venv/
venv/
dist/
build/
*.log
.DS_Store
Thumbs.db
"""


def _git(project: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return run([shutil.which("git") or "git", *apart.git_flags(), "-C", str(project), *args], timeout=timeout)


def _gh(*args: str, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    if args[0] not in ("auth", "--version"):
        apart.check()     # as QoreBit's account or not at all
    return subprocess.run([shutil.which("gh") or "gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                          creationflags=NO_WINDOW, cwd=cwd)


_new_enough: dict[tuple, bool] = {}


def gh_ready() -> bool:
    """GitHub's app is installed and new enough: since 2.80 it keeps two accounts on one computer
    properly apart. An older one could answer QoreBit with the computer's account."""
    exe = shutil.which("gh")
    if not exe:
        return False
    key = (exe, os.path.getmtime(exe))
    if key not in _new_enough:
        m = re.search(r"version (\d+)\.(\d+)", _gh("--version", timeout=30).stdout or "")
        _new_enough[key] = bool(m) and (int(m.group(1)), int(m.group(2))) >= (2, 80)
    return _new_enough[key]


def web_url(remote: str) -> str:
    """https://github.com/owner/repo from any GitHub remote address."""
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", remote.strip())
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else ""


def projects_dir() -> Path:
    """Where projects opened from GitHub live: Documents\\QoreBit Projects."""
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / "QoreBit Projects"


def repo_name(folder: Path) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", folder.name).strip("-.") or "my-project"
    return name[:90]


def accounts_in(status_text: str) -> list[dict]:
    """Every GitHub account the GitHub app is signed in to, and which one is in use."""
    out: list[dict] = []
    for line in status_text.splitlines():
        m = re.search(r"Logged in to \S+ (?:account|as) (\S+)", line)
        if m:
            out.append({"user": m.group(1).strip("()"), "active": None})
        elif out and "Active account:" in line:
            out[-1]["active"] = "true" in line.split("Active account:")[1]
    for i, a in enumerate(out):   # older GitHub app: one account, no "Active account" line
        if a["active"] is None:
            a["active"] = i == 0
    return out


class GitHub:
    def __init__(self, home: Path | None = None, settings: dict | None = None):
        self.lock = threading.Lock()
        self.job = {"state": "idle", "log": "", "what": ""}
        self.settings = settings if settings is not None else {}
        self.was = self.refused = ""     # the account in use before a new sign-in, and one that was turned away
        self.door = threading.Lock()
        if home and apart.use(home):
            # The first start with a sign-in of its own: keep the account QoreBit already used for
            # your sync. Any other account on this computer isn't QoreBit's to take.
            account = str(self.settings.get("sync_account") or "")
            if account and not self.stays_out(account) and gh_ready() and apart.has_key(account):
                apart.set_accounts([account], account)

    # -- whose account ---------------------------------------------------------------
    def stays_out(self, user: str) -> bool:
        """Accounts you never want in QoreBit, like your work one ("github_keep_out" in settings.json)."""
        return user.lower() in {str(u).lower() for u in self.settings.get("github_keep_out") or []}

    def me(self) -> tuple[str, str]:
        """QoreBit's GitHub account, asked from GitHub itself: (name, number). Anything that creates,
        saves or publishes goes through here first, so it can't end up on the wrong account."""
        out = _gh("api", "user", "--jq", '.login + " " + (.id|tostring)', timeout=30)
        parts = out.stdout.split()
        if out.returncode != 0 or len(parts) != 2:
            raise RuntimeError("Couldn't read your GitHub account name. Sign in to GitHub again (the GitHub button at the top).")
        login, mine = parts[0], apart.accounts()[1]
        if self.stays_out(login) or (mine and login.lower() != mine.lower()):
            raise RuntimeError(f"GitHub answered as {login}, which isn't QoreBit's account{f' ({mine})' if mine else ''}. "
                               "Nothing was sent. Sign in to GitHub again (the GitHub button at the top).")
        return login, parts[1]

    def _introduce(self) -> dict:
        """The account in use, with its number: asked once, so QoreBit's commits carry its name."""
        known = apart.who()
        if not known:
            login, number = self.me()
            known = {"login": login, "id": number}
            if apart.home():
                apart.remember(login, number)
        return known

    def _ours(self, address: str) -> None:
        owner = (web_url(address) + "////").split("/")[3]
        if self.stays_out(owner):
            raise RuntimeError(f"This project belongs to {owner} on GitHub, and that account is kept out of QoreBit. Nothing was sent.")

    def _keep_out(self) -> str:
        """Lets go of any account that stays out of QoreBit. Returns the one turned away since the last sign-in."""
        with self.door:
            for user in filter(self.stays_out, apart.accounts()[0]):
                self._let_go(user, back_to=self.was)
                self.refused = user
        return self.refused

    def _let_go(self, user: str, back_to: str = "") -> None:
        """QoreBit stops using an account. When this computer is signed in to it too, only QoreBit
        lets go: the computer's own sign-in keeps working."""
        if user in apart.computer_accounts() and not apart.keys_in_file():
            return apart.forget(user, back_to)
        out = _gh("auth", "logout", "--hostname", "github.com", "--user", user, timeout=30)
        if out.returncode != 0:
            raise ValueError("Couldn't sign out: " + (out.stderr or out.stdout or "").strip()[:200])
        if back_to and apart.accounts()[1] not in ("", back_to):
            _gh("auth", "switch", "--hostname", "github.com", "--user", back_to, timeout=30)
        apart.write_git()

    # -- status ----------------------------------------------------------------------
    def status(self, project: str | None) -> dict:
        refresh_path()
        info = {"git": bool(shutil.which("git")), "gh": gh_ready(), "signed_in": False,
                "user": "", "project": None, "job": self.snapshot()}
        if info["gh"]:
            try:
                self._keep_out()
                apart.check()
                out = _gh("auth", "status", "--hostname", "github.com", timeout=30)
                text = (out.stdout or "") + (out.stderr or "")
                info["signed_in"] = out.returncode == 0
                info["accounts"] = accounts_in(text) if info["signed_in"] else []
                active = [a["user"] for a in info["accounts"] if a["active"]]
                m = re.search(r"account (\S+)", text) or re.search(r"as (\S+)", text)
                info["user"] = active[0] if active else (m.group(1).strip("()") if (m and info["signed_in"]) else "")
            except Exception:
                pass
        if info["signed_in"] and apart.home():
            try:
                self._introduce()
            except Exception:
                pass
        if project and info["git"] and Path(project).is_dir():
            info["project"] = self.project_status(Path(project))
        return info

    def project_status(self, project: Path) -> dict:
        st = {"folder": project.name, "suggested": repo_name(project), "is_repo": False, "url": "",
              "changes": 0, "last_saved": "", "ahead": 0}
        if _git(project, "rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            return st
        st["is_repo"] = True
        st["url"] = web_url(_git(project, "remote", "get-url", "origin").stdout)
        st["changes"] = len([l for l in _git(project, "status", "--porcelain").stdout.splitlines() if l.strip()])
        st["last_saved"] = _git(project, "log", "-1", "--format=%cr").stdout.strip()
        ahead = _git(project, "rev-list", "--count", "@{u}..HEAD")
        st["ahead"] = int(ahead.stdout.strip()) if ahead.returncode == 0 and ahead.stdout.strip().isdigit() else 0
        return st

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.job)

    # -- actions (each runs in the background; the screen polls the job) ------------
    def _start(self, what: str, fn, *args) -> None:
        with self.lock:
            if self.job["state"] == "running":
                raise ValueError("GitHub is still busy with the last step. One moment.")
            self.job = {"state": "running", "log": "", "what": what, "url": ""}
        threading.Thread(target=self._wrap, args=(fn, args), daemon=True).start()

    def _wrap(self, fn, args) -> None:
        try:
            result = fn(*args) or {}
            with self.lock:
                self.job.update(state="done", **result)
        except Exception as e:
            with self.lock:
                self.job.update(state="failed", message=str(e)[:600])

    def _log(self, text: str) -> None:
        with self.lock:
            self.job["log"] = (self.job["log"] + text + "\n")[-4000:]

    def _step(self, proc: subprocess.CompletedProcess, what: str) -> str:
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        self._log(out)
        if proc.returncode != 0:
            raise RuntimeError(f"{what} didn't work: {out[-400:] or 'no details'}")
        return out

    def install_tools(self) -> None:
        if not WINDOWS:
            raise ValueError("Install git and gh (https://cli.github.com) from your package manager.")
        self._start("install", self._install)

    def _install(self) -> dict:
        for tool, pkg in (("git", "Git.Git"), ("gh", "GitHub.cli")):
            refresh_path()
            here = bool(shutil.which(tool))
            if here and (tool != "gh" or gh_ready()):
                continue
            if not shutil.which("winget"):
                raise RuntimeError("Windows' app installer (winget) is missing. Install 'App Installer' "
                                   "from the Microsoft Store, then try again.")
            self._log(f"{'Updating' if here else 'Installing'} {pkg}…")
            self._step(run(["winget", "upgrade" if here else "install", "-e", "--id", pkg, "--accept-source-agreements",
                            "--accept-package-agreements", "--silent"], timeout=900), f"Installing {tool}")
        refresh_path()
        return {"message": "GitHub tools are installed."}

    def sign_in(self, signins) -> str:
        """Signs in through the browser, hidden: the one-time code shows in QoreBit and is
        copied, so it only needs pasting on the GitHub page."""
        refresh_path()
        gh = shutil.which("gh")
        if not gh:
            raise ValueError("Install the GitHub tools first (step 1).")
        self.was, self.refused = apart.accounts()[1], ""
        signins.start("github", [gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https",
                                 "--web", "--clipboard", "--skip-ssh-key"], "GitHub", after=self._signed_in)
        return "GitHub opens in your browser. Paste the code QoreBit shows you, then approve."

    def _signed_in(self) -> str:
        """After a sign-in. If the browser was on an account that stays out of QoreBit, lets go of it
        again and returns what to tell the user."""
        new = self._keep_out()
        if not new:
            apart.write_git()
            return ""
        return (f"Your browser is signed in to {new}, and that account is kept out of QoreBit, so nothing changed. "
                "Sign out of it on github.com (or copy the page's address into a private window), then try again.")

    def switch(self, user: str) -> str:
        """Uses another GitHub account you've signed in to in QoreBit."""
        refresh_path()
        if self.stays_out(user):
            raise ValueError(f"{user} is kept out of QoreBit.")
        out = _gh("auth", "switch", "--hostname", "github.com", "--user", user, timeout=30)
        if out.returncode != 0:
            raise ValueError("Couldn't switch GitHub accounts: " + ((out.stderr or out.stdout or "").strip()[:200]
                                                               or "try signing in to that account again."))
        apart.write_git()     # QoreBit's commits follow the account in use
        return f"QoreBit now uses your GitHub account {user}."

    def sign_out(self, user: str) -> str:
        refresh_path()
        self._let_go(user)
        return f"QoreBit signed out of {user} on GitHub."

    # -- starting from a project that's already on GitHub ----------------------------
    def repos(self) -> list[dict]:
        out = _gh("repo", "list", "--limit", "200", "--json", "nameWithOwner,name,description,isPrivate,updatedAt",
                  timeout=60)
        if out.returncode != 0:
            raise ValueError("Couldn't list your GitHub projects. Sign in to GitHub first.")
        repos = json.loads(out.stdout or "[]")
        for r in repos:
            r["local"] = str(projects_dir() / r["name"]) if (projects_dir() / r["name"]).is_dir() else ""
        return sorted(repos, key=lambda r: r.get("updatedAt", ""), reverse=True)

    def clone(self, repo: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
            raise ValueError("Pick one of your GitHub projects.")
        self._start("clone", self._clone, repo)

    def _clone(self, repo: str) -> dict:
        target = projects_dir() / repo.split("/")[1]
        if target.is_dir() and any(target.iterdir()):
            if web_url(_git(target, "remote", "get-url", "origin").stdout).lower() != f"https://github.com/{repo}".lower():
                target = projects_dir() / repo.replace("/", "-")
        if target.is_dir() and (target / ".git").exists():
            self._step(_git(target, "pull", "--ff-only", timeout=600), "Getting the latest version")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            self._step(_gh("repo", "clone", repo, str(target), timeout=900), "Downloading the project")
        return {"path": str(target), "url": f"https://github.com/{repo}", "message": f"{repo.split('/')[1]} is ready."}

    def explore(self, text: str) -> None:
        """Gets any GitHub project (yours or anyone's public one) to look at."""
        text = (text or "").strip().split("?")[0].split("#")[0]
        if "github.com" in text:
            text = "/".join(re.split(r"github\.com[/:]", text, maxsplit=1)[1].split("/")[:2])
        m = re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", text)
        if not m:
            raise ValueError("Paste a GitHub link, like https://github.com/owner/project.")
        repo = f"{m.group(1)}/{m.group(2)}"
        if not shutil.which("git"):
            raise ValueError("Git isn't installed yet. Open Save to GitHub and press Get the tools.")
        self._start("clone", self._explore, repo)

    def _explore(self, repo: str) -> dict:
        target = projects_dir() / "Explore" / repo.replace("/", "-")
        if (target / ".git").exists():
            _git(target, "pull", "--ff-only", timeout=600)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            signed_in = shutil.which("gh") and _gh("auth", "status", timeout=30).returncode == 0
            out = _gh("repo", "clone", repo, str(target), "--", "--depth", "50", timeout=900) if signed_in else \
                run([shutil.which("git") or "git", "clone", "--depth", "50", f"https://github.com/{repo}.git", str(target)], timeout=900)
            self._step(out, "Downloading the project")
        return {"path": str(target), "url": f"https://github.com/{repo}", "message": f"{repo} is ready to explore.", "explore": repo}

    def connect(self, project: str, name: str, private: bool = True) -> None:
        folder = Path(project or "")
        if not folder.is_dir():
            raise ValueError("Choose a project folder first.")
        name = repo_name(Path(name.strip() or folder.name))
        self._start("connect", self._connect, folder, name, private)

    def _ensure_identity(self, folder: Path) -> None:
        """Commits need a name and email: QoreBit's GitHub account and its private noreply address.
        It's set in the project itself, so the computer's own name (say, your work one) never gets in."""
        if _git(folder, "config", "--local", "user.email").stdout.strip():
            return
        me = self._introduce()
        _git(folder, "config", "user.name", me["login"])
        _git(folder, "config", "user.email", f"{me['id']}+{me['login']}@users.noreply.github.com")

    def _first_commit(self, folder: Path) -> None:
        if _git(folder, "rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            self._step(_git(folder, "init", "-b", "main"), "Preparing the folder")
        ignore = folder / ".gitignore"
        if not ignore.exists():
            ignore.write_text(GITIGNORE, encoding="utf-8")
        self._ensure_identity(folder)
        _git(folder, "add", "-A")
        if _git(folder, "rev-parse", "--verify", "HEAD").returncode != 0 or _git(folder, "status", "--porcelain").stdout.strip():
            self._step(_git(folder, "commit", "--allow-empty", "-m", "First save from QoreBit"), "Saving")

    def _connect(self, folder: Path, name: str, private: bool) -> dict:
        self.me()
        remote = _git(folder, "remote", "get-url", "origin").stdout.strip()
        self._ours(remote)
        self._first_commit(folder)
        if remote:
            self._step(_git(folder, "push", "-u", "origin", "HEAD", timeout=600), "Uploading")
            return {"url": web_url(remote), "message": "Saved to GitHub."}
        self._step(_gh("repo", "create", name, "--private" if private else "--public", "--source", ".",
                       "--remote", "origin", "--push", cwd=folder, timeout=600), "Creating the GitHub home")
        url = web_url(_git(folder, "remote", "get-url", "origin").stdout)
        return {"url": url, "message": f"Your project now has a {'private ' if private else ''}home on GitHub."}

    def save(self, project: str, message: str = "") -> None:
        folder = Path(project or "")
        if not folder.is_dir():
            raise ValueError("Choose a project folder first.")
        self._start("save", self._save, folder, message)

    def _save(self, folder: Path, message: str) -> dict:
        remote = _git(folder, "remote", "get-url", "origin").stdout.strip()
        if not remote:
            raise RuntimeError("This project isn't connected to GitHub yet.")
        self._ours(remote)
        self._ensure_identity(folder)
        _git(folder, "add", "-A")
        changed = bool(_git(folder, "status", "--porcelain").stdout.strip())
        if changed:
            msg = (message.strip() or "Saved from QoreBit")[:200]
            self._step(_git(folder, "commit", "-m", msg), "Saving")
        self._step(_git(folder, "push", "-u", "origin", "HEAD", timeout=600), "Uploading")
        url = web_url(_git(folder, "remote", "get-url", "origin").stdout)
        return {"url": url, "message": "Saved to GitHub." if changed else "Everything was already saved."}

    def update_quietly(self, project: str) -> bool:
        """Gets the newest version of a project from GitHub (what you saved on another computer),
        only when nothing here is unsaved, so nothing of yours is ever overwritten."""
        folder = Path(project) if project else None
        if not (folder and (folder / ".git").exists() and shutil.which("git")):
            return False
        try:
            if _git(folder, "status", "--porcelain", timeout=30).stdout.strip():
                return False
            if _git(folder, "rev-parse", "--abbrev-ref", "@{u}", timeout=30).returncode != 0:
                return False
            return _git(folder, "pull", "--ff-only", "--quiet", timeout=120).returncode == 0
        except Exception:
            return False

    def save_now_blocking(self, project: str, message: str) -> str:
        """Auto-save after a task: runs right away, quietly. Returns what happened."""
        folder = Path(project)
        if not (shutil.which("git") and folder.is_dir()):
            return ""
        if not _git(folder, "remote", "get-url", "origin").stdout.strip():
            return ""
        if not _git(folder, "status", "--porcelain").stdout.strip():
            return ""
        with self.lock:
            if self.job["state"] == "running":
                return ""
            self.job = {"state": "running", "log": "", "what": "autosave", "url": ""}
        self._wrap(self._save, (folder, message))
        job = self.snapshot()
        return job.get("message", "") if job["state"] == "done" else "Auto-save to GitHub didn't work: " + job.get("message", "")
