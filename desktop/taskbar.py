"""Make QoreBit's window its own app on the Windows taskbar.

The window is Microsoft Edge in app mode, so Windows treats it as Edge: pinning it pins Edge,
and the pin opens an empty Edge page. Here the window is given QoreBit's own app ID and told how
to start QoreBit again, so it groups with the QoreBit shortcut and a pin starts QoreBit.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

APP_ID = "Noctera.QoreBit"


def relaunch_command() -> tuple[str, str]:
    """The command a pin runs, and the icon it shows."""
    script = Path(__file__).resolve().parent.parent / "QoreBit.pyw"
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"
    icon = script.parent.parent / "qorebit.ico"          # the installed app: {app}\qorebit.ico
    if not icon.exists():
        icon = script.parent / "packaging" / "qorebit.ico"
    return f'"{exe}" "{script}"', str(icon)


def is_ours(title: str) -> bool:
    return title == "QoreBit" or title.endswith("· QoreBit")


def _win():  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                    ("r3", ctypes.c_ushort), ("p", ctypes.c_void_p), ("pad", ctypes.c_void_p)]

    fmt = GUID(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3))
    iid = GUID(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))

    class Store:
        """A window's property store: read and write its taskbar strings."""

        def __init__(self, hwnd):
            self.p = ctypes.c_void_p()
            if ctypes.windll.shell32.SHGetPropertyStoreForWindow(wintypes.HWND(hwnd), ctypes.byref(iid),
                                                                 ctypes.byref(self.p)) != 0 or not self.p:
                raise OSError("no property store")
            vt = ctypes.cast(ctypes.cast(self.p, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            self._get, self._set = proto(vt[5]), proto(vt[6])
            self._release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])

        def get(self, pid):
            v = PROPVARIANT()
            try:
                if self._get(self.p, ctypes.byref(PROPERTYKEY(fmt, pid)), ctypes.byref(v)) == 0 and v.vt == 31:
                    return ctypes.wstring_at(v.p)
                return None
            finally:
                ctypes.windll.ole32.PropVariantClear(ctypes.byref(v))

        def set(self, pid, text):
            buf = ctypes.create_unicode_buffer(text)
            v = PROPVARIANT(vt=31, p=ctypes.cast(buf, ctypes.c_void_p))        # VT_LPWSTR; copied by the store
            return self._set(self.p, ctypes.byref(PROPERTYKEY(fmt, pid)), ctypes.byref(v))

        def close(self):
            self._release(self.p)

    return ctypes, wintypes, Store


def our_windows() -> list[int]:  # pragma: no cover - Windows only
    ctypes, wintypes, _ = _win()
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value.startswith("Chrome_WidgetWin"):
                title = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, title, 256)
                if is_ours(title.value):
                    found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def app_id_of(hwnd: int) -> str | None:  # pragma: no cover - Windows only
    store = _win()[2](hwnd)
    try:
        return store.get(5)
    finally:
        store.close()


def tag_windows() -> int:  # pragma: no cover - Windows only
    """Give each QoreBit window QoreBit's app ID and relaunch command. Returns how many changed."""
    Store = _win()[2]
    command, icon = relaunch_command()
    # Relaunch details first, the ID last: setting the ID is what makes the taskbar look again.
    values = [(2, command), (3, f"{icon},0"), (4, "QoreBit"), (5, APP_ID)]
    done = 0
    for hwnd in our_windows():
        try:
            store = Store(hwnd)
        except OSError:
            continue
        try:
            if store.get(5) == APP_ID and store.get(2) == command:
                continue
            for pid, text in values:
                store.set(pid, text)
            done += 1
        finally:
            store.close()
    return done


def keep_tagged(stop: threading.Event | None = None, seconds: float | None = None) -> threading.Thread | None:
    """Tag QoreBit's window as soon as it shows, and again if Edge resets it."""
    if os.name != "nt":
        return None
    end = time.time() + seconds if seconds else None

    def loop():
        while not (stop and stop.is_set()) and not (end and time.time() > end):
            try:
                tag_windows()
            except Exception:
                return
            time.sleep(1 if time.time() < start + 30 else 5)

    start = time.time()
    t = threading.Thread(target=loop, name="taskbar", daemon=True)
    t.start()
    return t
