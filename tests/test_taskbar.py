"""QoreBit's window is its own app on the taskbar, so pinning it pins QoreBit, not Edge."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desktop import taskbar  # noqa: E402


def test_which_windows_are_ours():
    assert taskbar.is_ours("QoreBit")
    assert taskbar.is_ours("✓ Done · QoreBit")
    assert not taskbar.is_ours("QoreBit releases · GitHub - Microsoft Edge")
    assert not taskbar.is_ours("New tab")


def test_pin_starts_qorebit():
    command, icon = taskbar.relaunch_command()
    assert command.endswith('QoreBit.pyw"')
    assert Path(icon).name == "qorebit.ico" and Path(icon).exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows taskbar")
def test_window_gets_qorebit_app_id():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    proc = proc_t(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("proc", proc_t), ("extra", ctypes.c_int), ("wextra", ctypes.c_int),
                    ("inst", wintypes.HINSTANCE), ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE),
                    ("brush", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]

    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    inst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW(proc=proc, inst=inst, name="Chrome_WidgetWin_QoreBitTest")
    assert user32.RegisterClassW(ctypes.byref(wc))
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    hwnd = user32.CreateWindowExW(0, wc.name, "QoreBit", 0x10CF0000, 0, 0, 300, 200, None, None, inst, None)
    assert hwnd
    try:
        assert hwnd in taskbar.our_windows()
        assert taskbar.tag_windows() >= 1
        assert taskbar.app_id_of(hwnd) == taskbar.APP_ID
        assert taskbar.tag_windows() == 0          # already tagged: left alone
    finally:
        user32.DestroyWindow(hwnd)
