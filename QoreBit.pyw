"""QoreBit by Noctera: start the app. Opens a window where you talk to the manager and watch the team.

    pythonw QoreBit.pyw            normal start (the installer's shortcut does this)
    python QoreBit.pyw --selftest  check the install works, then exit
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from desktop.paths import WINDOWS, data_dir, python_console, refresh_path  # noqa: E402


WINDOW_GRACE = 180   # seconds without a word from the window before QoreBit closes


def log_error(where: str) -> None:
    """Adds an error to crash.log (newest last) without stopping QoreBit."""
    try:
        log = data_dir() / "crash.log"
        old = log.read_text(encoding="utf-8")[-20000:] if log.exists() else ""
        log.write_text(old + f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} · {where}\n" + traceback.format_exc(), encoding="utf-8")
    except Exception:
        pass


def message_box(text: str) -> None:
    if WINDOWS:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "QoreBit", 0x10)
    else:
        print(text, file=sys.stderr)


def find_edge() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            exe = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if exe.exists():
                return str(exe)
    return shutil.which("msedge")


def already_running(lock: Path) -> str | None:
    """If QoreBit is open already, returns its address so we just show another window."""
    try:
        info = json.loads(lock.read_text(encoding="utf-8"))
        token = info["url"].split("#", 1)[1]
        req = urllib.request.Request(info["url"].split("#")[0] + "api/ping", data=b"{}", method="POST",
                                     headers={"X-Token": token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2) as r:
            if r.status == 200:
                return info["url"]
    except Exception:
        return None
    return None


def mark_clean_exit(profile: Path) -> None:
    """Tells Edge its last window closed normally, so it never opens with a "didn't shut down
    correctly" message (an update has to close the old window, which Edge can take for a crash)."""
    prefs = profile / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8"))
        p = data.setdefault("profile", {})
        if p.get("exit_type") != "Normal" or p.get("exited_cleanly") is not True:
            p["exit_type"], p["exited_cleanly"] = "Normal", True
            prefs.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        pass


def open_window(url: str, home: Path) -> subprocess.Popen | None:
    """A window of its own: Microsoft Edge in app mode (no tabs or address bar), else the browser."""
    edge = find_edge() if WINDOWS else None
    if edge:
        mark_clean_exit(home / "window")
        return subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={home / 'window'}",
                                 "--window-size=1320,860", "--no-first-run", "--no-default-browser-check",
                                 "--hide-crash-restore-bubble", "--disable-session-crashed-bubble"])
    webbrowser.open(url)
    return None


def selftest() -> int:
    from desktop.server import App, serve_in_background
    home = Path(os.environ.get("QOREBIT_HOME") or data_dir())
    app = App(home)
    _, url = serve_in_background(app)
    token = url.split("#", 1)[1]
    req = urllib.request.Request(url.split("#")[0] + "api/state", headers={"X-Token": token})
    state = json.loads(urllib.request.urlopen(req, timeout=60).read())
    print("employees:", ", ".join(e["name"] for e in state["team"]["employees"]) or "(none installed)")
    print("left out:", len(state["team"]["skipped"]))
    print("apps:", {k: (v["installed"], v["version"]) for k, v in state["apps"].items()})
    # The team server starts and offers its tools.
    import asyncio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    root = Path(__file__).resolve().parent

    async def tools() -> list[str]:
        params = StdioServerParameters(command=python_console(), args=[
            str(root / "mcp_server.py"), "--workspace", str(home), "--team", str(app.team_file),
            "--log-dir", str(home / "runs" / "selftest")])
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            return sorted(t.name for t in (await s.list_tools()).tools)

    names = asyncio.run(tools())
    print("team tools:", names)
    assert names == ["check_work", "consult", "delegate", "results", "team_members"], names
    print("SELFTEST OK")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--no-window", action="store_true", help="Just serve; print the address")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--startup", action="store_true", help="Opened by Windows at sign-in")
    args = parser.parse_args()
    refresh_path()
    if args.selftest:
        sys.exit(selftest())

    home = data_dir()
    lock = home / "running.json"
    url = already_running(lock)
    if url:
        open_window(url, home)
        from desktop import taskbar
        t = taskbar.keep_tagged(seconds=20)
        if t:
            t.join()
        return

    import threading
    threading.excepthook = lambda a: log_error(f"In the background ({a.thread.name if a.thread else '?'})") \
        if a.exc_type is not SystemExit else None
    from desktop.server import App, serve_in_background
    app = App()
    app.start_update_checks()
    app.start_schedules()
    app.start_sync()
    server, url = serve_in_background(app, args.port)
    lock.write_text(json.dumps({"url": url, "pid": os.getpid()}), encoding="utf-8")
    try:
        if args.no_window:
            print(url, flush=True)
            app.quit_event.wait()
            return
        window = app.window = open_window(url, home)
        from desktop import taskbar
        taskbar.keep_tagged(app.quit_event)
        app.last_ping = time.time()
        while not app.quit_event.is_set():
            if window is not None and window.poll() is None:
                time.sleep(0.5)
                continue
            # The Edge we started is gone, but Edge often hands its window to another Edge process
            # and lets the first one end: the window is still open. Keep going while the page
            # checks in (every 20 seconds; once a minute or so when minimized), and only close
            # once it has stopped for three minutes.
            if time.time() - app.last_ping > WINDOW_GRACE:
                break
            time.sleep(2)
    except Exception as e:
        log_error("QoreBit stopped")
        message_box(f"QoreBit stopped because of an error ({type(e).__name__}: {str(e)[:200]}).\n\n"
                    f"Details were saved to:\n{home / 'crash.log'}")
    finally:
        for step in (app.quit, server.shutdown, lock.unlink):
            try:
                step()
            except Exception:
                log_error("While closing")
        # Closing: don't wait on background threads. (No stdout to flush: pythonw has none.)
        os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException as e:
        log_error("QoreBit stopped")
        message_box(f"QoreBit stopped because of an error ({type(e).__name__}: {str(e)[:200]}).\n\n"
                    f"Details were saved to:\n{data_dir() / 'crash.log'}")
        raise
