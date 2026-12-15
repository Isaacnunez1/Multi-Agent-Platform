"""Opening QoreBit when you sign in to Windows (the per-user Run key; no admin needed)."""

import sys
from pathlib import Path

from .paths import ROOT, WINDOWS

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "QoreBit"


def command() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    return f'"{pythonw}" "{ROOT / "QoreBit.pyw"}" --startup'


def supported() -> bool:
    """Only the installed app (not a copy run from source) registers itself."""
    return WINDOWS and (ROOT / "VERSION").exists()


def apply(enabled: bool) -> bool:
    """Turns opening at sign-in on or off. Returns whether it is on."""
    if not supported():
        return False
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
    return enabled
