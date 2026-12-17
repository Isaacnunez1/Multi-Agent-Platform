"""QoreBit stays open while its window does, and closes without an error box when it's gone."""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RUN = textwrap.dedent('''
    import importlib.util, subprocess, sys, threading, time, json, urllib.request
    sys.stdout = sys.stderr = None                  # like pythonw.exe: no console to write to
    OUT = sys.argv[2]
    import importlib.machinery
    spec = importlib.util.spec_from_loader("qb", importlib.machinery.SourceFileLoader("qb", sys.argv[1] + "/QoreBit.pyw"))
    qb = importlib.util.module_from_spec(spec); spec.loader.exec_module(qb)
    qb.WINDOW_GRACE = 4
    qb.message_box = lambda text: open(OUT + "/box.txt", "w").write(text)
    def window(url, home):                           # Edge hands the window on and exits at once
        def page():                                  # ...while the page keeps checking in for a while
            token = url.split("#", 1)[1]
            for _ in range(6):
                req = urllib.request.Request(url.split("#")[0] + "api/ping", data=b"{}", method="POST",
                                             headers={"X-Token": token, "Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=5).read()
                open(OUT + "/pings.txt", "a").write("ping\\n")
                time.sleep(1)
        threading.Thread(target=page, daemon=True).start()
        return subprocess.Popen([sys.executable, "-c", "pass"])
    qb.open_window = window
    sys.argv = ["QoreBit.pyw"]
    try:
        qb.main()
    except BaseException as e:
        qb.log_error("QoreBit stopped"); qb.message_box(str(e)); raise
''')


def test_window_handed_on_keeps_qorebit_open_and_closing_shows_no_error(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    script = tmp_path / "run.py"
    script.write_text(RUN)
    started = time.time()
    proc = subprocess.run([sys.executable, str(script), str(ROOT), str(tmp_path)], timeout=120,
                          env={**os.environ, "QOREBIT_HOME": str(home)}, capture_output=True, text=True)
    took = time.time() - started
    assert proc.returncode == 0, proc.stderr
    assert not (tmp_path / "box.txt").exists(), (tmp_path / "box.txt").read_text()
    assert not (home / "crash.log").exists(), (home / "crash.log").read_text()
    assert (tmp_path / "pings.txt").read_text().count("ping") == 6      # it stayed up while the page talked
    assert took >= 6 + 4 - 1                                            # and closed only after it went quiet
    assert not (home / "running.json").exists()
