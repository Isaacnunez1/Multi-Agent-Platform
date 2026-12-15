"""Where things live: the app's own files, the user's data, and the AI apps on PATH."""

import hashlib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the repo / installed app folder
UI = Path(__file__).resolve().parent / "ui"
WINDOWS = os.name == "nt"


APP_NAME = "QoreBit"


def data_dir() -> Path:
    """Per-user data: settings, the user's team.toml, conversation logs. The app was called
    MixTeam before: its data moves over the first time QoreBit starts."""
    custom = os.environ.get("QOREBIT_HOME") or os.environ.get("MIXTEAM_HOME")
    if custom:
        d = Path(custom)
    elif WINDOWS:
        base = Path(os.environ.get("APPDATA", Path.home()))
        d = base / "QoreBit"
        migrate(base / "MixTeam", d)
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        d = base / "qorebit"
        migrate(base / "mixteam", d)
    d.mkdir(parents=True, exist_ok=True)
    return d


def migrate(old: Path, new: Path) -> None:
    """Copies the old MixTeam settings, team and logs into the new folder (once)."""
    if new.exists() or not old.is_dir():
        return
    try:
        shutil.copytree(old, new, ignore=shutil.ignore_patterns("window", "running.json", "crash.log"))
    except OSError:
        pass


def team_file(home: Path | None = None) -> Path:
    """The user's own copy of team.toml, so their edits survive app updates. A copy the user
    never edited follows the app's newest team.toml; an edited one is left alone."""
    home = home or data_dir()
    mine, base = home / "team.toml", home / "team.toml.base"   # base: hash of the copy we made
    bundled = (ROOT / "team.toml").read_bytes()
    custom = home / "custom_agents.toml"   # employees you made in QoreBit, kept apart so updates keep them
    if custom.exists() and BAD_MODEL in custom.read_bytes():
        custom.write_bytes(custom.read_bytes().replace(BAD_MODEL, b""))
    if custom.exists():
        bundled = bundled.rstrip(b"\n") + b"\n" + custom.read_bytes()
    untouched = mine.exists() and base.exists() and \
        base.read_text(encoding="utf-8").strip() == hashlib.sha256(mine.read_bytes()).hexdigest()
    if not mine.exists() or (untouched and mine.read_bytes() != bundled):
        mine.write_bytes(bundled)
        base.write_text(hashlib.sha256(bundled).hexdigest(), encoding="utf-8")
    _drop_bad_model(mine)
    return mine


BAD_MODEL = b'"-m", "gpt-6-astra", '   # 0.1.12 and older named a model ChatGPT plans don't offer


def _drop_bad_model(mine: Path) -> None:
    """GPT employees use Codex's default model instead of one ChatGPT refuses."""
    for f in (mine.parent / "custom_agents.toml", mine):
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if BAD_MODEL in data:
            f.write_bytes(data.replace(BAD_MODEL, b""))


def python_console() -> str:
    """The Python that runs the MCP server: python.exe, never pythonw.exe (it needs stdio)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _registry_path() -> list[str]:
    import winreg
    parts = []
    for root, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                value, _ = winreg.QueryValueEx(k, "Path")
                parts += [os.path.expandvars(p) for p in value.split(";") if p]
        except OSError:
            pass
    return parts


def refresh_path() -> None:
    """Pick up apps installed after this app started (installers change PATH for new
    processes only), plus the usual install folders of Claude Code, Node.js and npm."""
    home = Path.home()
    extra = [str(home / ".local" / "bin"), str(home / ".grok" / "bin"), str(home / ".muse" / "bin")]
    if WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        extra += [str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "cmd"),
                  str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI"),
                  str(local / "Programs" / "Git" / "cmd"), str(local / "Programs" / "muse" / "bin")]
        extra += _registry_path()
        extra += [str(Path(os.environ.get("APPDATA", home)) / "npm"),
                  str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs")]
    current = os.environ.get("PATH", "").split(os.pathsep)
    seen, merged = set(), []
    for p in current + extra:
        key = os.path.normcase(p.rstrip("\\/"))
        if p and key not in seen:
            seen.add(key)
            merged.append(p)
    os.environ["PATH"] = os.pathsep.join(merged)
