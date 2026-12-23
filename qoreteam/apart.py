"""QoreBit stays apart from the accounts and the setup this computer already has.

QoreBit often runs on a work computer, where GitHub is signed in to the work account and Claude
Code is set up with instructions about the job. None of that is QoreBit's business:

- GitHub: QoreBit has a sign-in of its own, in its data folder (github/). Signing in, switching or
  signing out in QoreBit never changes the computer's account, that account never shows up in
  QoreBit, and nothing QoreBit creates, saves or publishes can land on it.
- git: QoreBit's commits carry QoreBit's GitHub name and its uploads use QoreBit's sign-in. The
  computer's git settings are read (so things like a proxy keep working) and never changed.
- Claude: the manager and the Claude employees go by QoreBit's rules and the project's own files,
  not by the computer's personal instructions, hooks, skills, connectors and notes (~/.claude).

The app calls use() once when it starts, and everything it starts after that inherits it. When the
team runs by hand, outside the app, use() is never called and nothing here changes anything.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

ENV = "QOREBIT_APART"     # QoreBit's data folder, once use() has run
HOST = "github.com"
_computer: dict[str, str | None] = {}     # the GitHub folder and git settings set for the whole computer, if any


def home() -> Path | None:
    """QoreBit's data folder, or None outside the QoreBit app."""
    value = os.environ.get(ENV)
    return Path(value) if value else None


def folder() -> Path | None:
    """Where QoreBit's own GitHub sign-in lives."""
    h = home()
    return h / "github" if h else None


def _write(path: Path, text: str) -> None:
    """Swaps the file in whole, and only when it says something new: git may be reading it right now."""
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def use(data: Path, refresh: bool = True) -> bool:
    """From here on, this program and everything it starts has QoreBit's own GitHub, git and Claude
    setup. Returns True the very first time (QoreBit has no GitHub sign-in of its own yet).
    refresh=False: just join in, for the programs QoreBit starts."""
    inherited = home() is not None and not _computer     # QoreBit started this program: it's all set already
    if not _computer:
        _computer.update(gh=None if inherited else os.environ.get("GH_CONFIG_DIR"),
                         git=None if inherited else os.environ.get("GIT_CONFIG_GLOBAL"))
    data = Path(data)
    own = data / "github"
    own.mkdir(parents=True, exist_ok=True)
    first = not (own / "config.yml").exists()
    if first:     # the version tells GitHub's app this folder already has its newest layout
        _write(own / "config.yml", 'version: "1"\ngit_protocol: https\n')
    os.environ.update({ENV: str(data), "GH_CONFIG_DIR": str(own), "GIT_CONFIG_GLOBAL": str(own / "gitconfig")})
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):     # a key set for the whole computer would win over QoreBit's sign-in
        os.environ.pop(name, None)
    if refresh or not (own / "gitconfig").exists():
        write_git()
        mine = {Path.home() / ".claude", Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")}
        _write(data / "claude_setup.json", json.dumps({"autoMemoryEnabled": False, "claudeMdExcludes": sorted(
            p for m in mine for p in ((m / "CLAUDE.md").as_posix(), (m / "rules").as_posix() + "/**"))}, indent=2))
    return first


# -- GitHub accounts ------------------------------------------------------------------
def accounts(where: Path | None = None) -> tuple[list[str], str]:
    """Everyone a GitHub folder is signed in to, and the one in use (QoreBit's own folder by default)."""
    where = where or folder()
    try:
        lines = (where / "hosts.yml").read_text(encoding="utf-8").splitlines() if where else []
    except OSError:
        lines = []
    users, active, host, block, names = [], "", "", 0, 0
    for line in lines:
        indent = len(line) - len(line.lstrip())
        key, _, value = (part.strip().strip("\"'") for part in line.partition(":"))
        if not key:
            continue
        if not indent:
            host, block = key, 0
        elif host == HOST and block and indent > block:
            names = names or indent
            if indent == names:     # anything deeper belongs to that account
                users.append(key)
        elif host == HOST:
            block = indent if key == "users" else 0
            active = value if key == "user" else active
    return users or ([active] if active else []), active


def computer_accounts() -> list[str]:
    """Everyone this computer itself is signed in to, outside QoreBit."""
    if _computer.get("gh"):
        where = Path(str(_computer["gh"]))
    elif os.environ.get("XDG_CONFIG_HOME"):
        where = Path(os.environ["XDG_CONFIG_HOME"]) / "gh"
    elif os.name == "nt":
        where = Path(os.environ.get("APPDATA", Path.home())) / "GitHub CLI"
    else:
        where = Path.home() / ".config" / "gh"
    return accounts(where)[0]


def set_accounts(users: list[str], active: str) -> None:
    """Who QoreBit is signed in to. Only names go in this file: the keys stay in Windows' own vault."""
    hosts = folder() / "hosts.yml"
    if users:
        _write(hosts, f"{HOST}:\n    git_protocol: https\n    users:\n" + "".join(f'        "{u}":\n' for u in users) +
               f'    user: "{active}"\n')
    else:
        hosts.unlink(missing_ok=True)
    write_git()


def forget(user: str, back_to: str = "") -> None:
    """QoreBit lets go of an account. Its key stays where it is, for the computer to use."""
    users, active = accounts()
    left = [u for u in users if u != user]
    set_accounts(left, back_to if back_to in left else active if active in left else left[0] if left else "")


def has_key(user: str) -> bool:
    """This computer has a saved sign-in for exactly this account (the key itself is thrown away)."""
    gh = shutil.which("gh")
    return bool(gh) and subprocess.run([gh, "auth", "token", "--hostname", HOST, "--user", user], capture_output=True, timeout=30,
                                       stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0


def check() -> None:
    """Lets go of an account whose key is gone. GitHub's app wouldn't say so: it would quietly use the
    key of whoever signed in last on this computer, which may well be the work account."""
    while home() and shutil.which("gh") and (user := accounts()[1]) and not has_key(user):
        forget(user)


def keys_in_file() -> bool:
    """On a computer without a vault, GitHub's app keeps the keys in QoreBit's own folder instead."""
    try:
        return "oauth_token" in (folder() / "hosts.yml").read_text(encoding="utf-8")
    except (OSError, TypeError):
        return False


# -- git ------------------------------------------------------------------------------
def who() -> dict:
    """The account in use as {"login", "id"}, once GitHub has told us its number."""
    try:
        me = json.loads((folder() / "account.json").read_text(encoding="utf-8"))
        return me if me["login"] == accounts()[1] and re.fullmatch(r"\d+", str(me["id"])) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def remember(login: str, number: str) -> None:
    _write(folder() / "account.json", json.dumps({"login": login, "id": number}))
    write_git()


def git_helpers() -> list[str]:
    """How git signs in to GitHub from QoreBit. The empty one drops every other sign-in this computer
    has. Then QoreBit's account, asked for by name: git gets that one or none at all. (GitHub's own
    helper isn't used, because when signed out it hands over whoever signed in last on the computer.)"""
    user = accounts()[1]
    if not user:
        return [""]
    gh = (shutil.which("gh") or "gh").replace("\\", "/")
    ask = (f"GH_CONFIG_DIR={shlex.quote(folder().as_posix())} {shlex.quote(gh)} auth token "
           f"--hostname {HOST} --user {shlex.quote(user)}")
    return ["", f"!f() {{ [ x$1 = xget ] || return 0; key=$({ask}) && echo username={shlex.quote(user)} && echo password=$key; }}; f"]


def git_flags() -> list[str]:
    """For the app's own git commands: QoreBit's sign-in, even in a folder that has another one set."""
    return [part for h in git_helpers() for part in ("-c", f"credential.https://{HOST}.helper={h}")] if home() else []


def write_git() -> None:
    """QoreBit's own git settings. The computer's come first, so QoreBit's name and sign-in win."""
    def quoted(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    me = who()
    name, email = (me["login"], f"{me['id']}+{me['login']}@users.noreply.github.com") if me else ("QoreBit", "qorebit@localhost")
    computer = _computer.get("git")
    lines = ["# Written by QoreBit, for QoreBit only. It reads the computer's own git settings and never changes them."]
    for path in [computer] if computer else ["~/.config/git/config", "~/.gitconfig"]:
        lines += ["[include]", "\tpath = " + quoted(path.replace("\\", "/"))]
    lines += ["[user]", "\tname = " + quoted(name), "\temail = " + quoted(email)]
    for host in (HOST, "gist." + HOST):
        lines += [f'[credential "https://{host}"]'] + ["\thelper = " + quoted(h) for h in git_helpers()]
    _write(folder() / "gitconfig", "\n".join(lines) + "\n")


# -- Claude ---------------------------------------------------------------------------
def claude(cmd: list[str]) -> list[str]:
    """A Claude Code command that leaves out the computer's personal Claude setup, which may be all
    about your job: its instructions, hooks, skills, connectors and notes. The project's own CLAUDE.md
    and settings still count."""
    if not home() or not cmd or Path(cmd[0]).stem.lower() != "claude" or "--setting-sources" in cmd:
        return cmd
    more = [] if "--settings" in cmd else ["--settings", str(home() / "claude_setup.json")]
    more += [] if "--strict-mcp-config" in cmd else ["--strict-mcp-config"]
    return [cmd[0], "--setting-sources", "project,local", *more, *cmd[1:]]
