"""How much of each AI plan is used up, read from the AI apps themselves.

Claude Code answers a "get_usage" request without calling a model, and Codex's app-server
answers "account/rateLimits/read". Both report percentages of the plan's 5-hour and weekly
limits and when they reset. Nothing here costs anything or uses up the plan.
"""

import json
import queue
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone

from qoreteam import apart

from .apps import NO_WINDOW
from .paths import refresh_path

CLAUDE_WINDOWS = {"five_hour": "Next few hours", "seven_day": "This week",
                  "seven_day_opus": "This week (Opus)", "seven_day_sonnet": "This week (Sonnet)"}


def _iso(value) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e12 else 1)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class _Proc:
    """A child process we talk to in JSON lines, with a reader thread and a deadline."""

    def __init__(self, args: list[str]):
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                  errors="replace", creationflags=NO_WINDOW)
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, obj: dict) -> None:
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def wait_for(self, match, timeout: float) -> dict | None:
        end = time.time() + timeout
        while (left := end - time.time()) > 0:
            try:
                line = self.lines.get(timeout=left)
            except queue.Empty:
                break
            if line is None:
                break
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if match(msg):
                return msg
        return None

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.p.kill()


def claude_usage(timeout: float = 25) -> dict:
    exe = shutil.which("claude")
    if not exe:
        return {"ok": False, "why": "not_installed"}
    proc = _Proc(apart.claude([exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]))
    try:
        proc.send({"type": "control_request", "request_id": "usage",
                   "request": {"subtype": "get_usage", "skip_behaviors": True}})
        msg = proc.wait_for(lambda m: m.get("type") == "control_response", timeout)
    finally:
        proc.close()
    if not msg:
        return {"ok": False, "why": "no_answer"}
    resp = msg.get("response") or {}
    if resp.get("subtype") == "error":
        return {"ok": False, "why": "error", "detail": str(resp.get("error", ""))[:200]}
    data = resp.get("response") or {}
    return parse_claude(data)


def parse_claude(data: dict) -> dict:
    limits = data.get("rate_limits") or {}
    windows = []
    for key, label in CLAUDE_WINDOWS.items():
        w = limits.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            used = w.get("utilization_precise", w.get("utilization"))
            windows.append({"key": key, "label": label, "used": round(float(used), 1),
                            "resets": _iso(w.get("resets_at"))})
    plan = str(data.get("subscription_type") or "").replace("_", " ").title()
    if not windows:
        return {"ok": False, "why": "no_plan", "plan": plan}
    return {"ok": True, "plan": plan, "windows": windows}


def codex_usage(timeout: float = 25) -> dict:
    exe = shutil.which("codex")
    if not exe:
        return {"ok": False, "why": "not_installed"}
    proc = _Proc([exe, "app-server"])
    try:
        proc.send({"id": 0, "method": "initialize",
                   "params": {"clientInfo": {"name": "qorebit", "title": "QoreBit", "version": "1"}}})
        if not proc.wait_for(lambda m: m.get("id") == 0, timeout):
            return {"ok": False, "why": "no_answer"}
        proc.send({"method": "initialized"})
        proc.send({"id": 1, "method": "account/rateLimits/read"})
        msg = proc.wait_for(lambda m: m.get("id") == 1, timeout)
    finally:
        proc.close()
    if not msg:
        return {"ok": False, "why": "no_answer"}
    if msg.get("error"):
        text = str(msg["error"].get("message", ""))
        return {"ok": False, "why": "signed_out" if "auth" in text.lower() else "error", "detail": text[:200]}
    return parse_codex(msg.get("result") or {})


def _codex_label(minutes) -> str:
    if not minutes:
        return "Limit"
    if minutes <= 6 * 60:
        return "Next few hours"
    if minutes <= 8 * 24 * 60:
        return "This week"
    return "This month"


def parse_codex(result: dict) -> dict:
    snap = result.get("rateLimits") or {}
    windows = []
    for key in ("primary", "secondary"):
        w = snap.get(key)
        if isinstance(w, dict) and w.get("usedPercent") is not None:
            windows.append({"key": key, "label": _codex_label(w.get("windowDurationMins")),
                            "used": float(w["usedPercent"]), "resets": _iso(w.get("resetsAt"))})
    plan = str(snap.get("planType") or "").replace("_", " ").title()
    if not windows:
        return {"ok": False, "why": "no_plan", "plan": plan}
    return {"ok": True, "plan": plan, "windows": windows}


class Usage:
    """Keeps the latest readings; refreshes in the background, at most once a minute."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = {"claude": None, "codex": None, "checked": 0}
        self.running = False

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.data)

    def refresh(self, force: bool = False) -> None:
        with self.lock:
            if self.running or (not force and time.time() - self.data["checked"] < 60):
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        refresh_path()
        out = {}

        def one(name, fn):
            try:
                out[name] = fn()
            except Exception as e:
                out[name] = {"ok": False, "why": "error", "detail": f"{type(e).__name__}: {e}"[:200]}

        threads = [threading.Thread(target=one, args=a) for a in (("claude", claude_usage), ("codex", codex_usage))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with self.lock:
            self.data.update(out, checked=time.time())
            self.running = False
