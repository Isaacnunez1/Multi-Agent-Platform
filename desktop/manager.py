"""The manager: Claude Opus run headless by Claude Code, with the team's MCP tools.

Each message you send is one `claude -p` turn in the project folder. Turns after the
first resume the same conversation, so the manager remembers what was said. Its output
(stream-json) and the team's job log become events the window shows.
"""

import json
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .apps import NO_WINDOW
from mixteam.config import personas

from .paths import ROOT, WINDOWS, python_console, refresh_path

TEAM_TOOLS = ["mcp__team__team_members", "mcp__team__delegate", "mcp__team__consult", "mcp__team__results"]
# The manager plans and checks; employees do the work. It may read, never edit or run.
MANAGER_ALLOWED = TEAM_TOOLS + ["Read", "Glob", "Grep"]
MANAGER_DENIED = ["Edit", "Write", "NotebookEdit", "Bash", "Agent", "Task"]
APPEND = ("You are {name}, the manager, inside the QoreBit desktop app. Your personality: {personality} "
          "The user cannot approve tool permissions here, and you cannot edit files or run commands "
          "yourself: hand all such work to employees with the team tools, cheapest capable employee "
          "first. Start by calling team_members. Talk to the user like a friendly person, not a "
          "report: short, warm, plain words, no jargon. Call employees by their names and say who did what. "
          "Each employee has a position (their job title) where they excel: give each job to the person "
          "whose position fits it. When someone new joins, they add to the team and never replace anyone.")


class Feed:
    """An append-only list of events the window polls."""

    def __init__(self):
        self.items: list[dict] = []
        self.lock = threading.Lock()

    def add(self, type_: str, **fields) -> dict:
        with self.lock:
            ev = {"id": len(self.items), "type": type_, "t": time.time(), **fields}
            self.items.append(ev)
            return ev

    def since(self, n: int) -> list[dict]:
        with self.lock:
            return self.items[max(0, n):]


def tool_summary(name: str, args: dict) -> str:
    short = name.removeprefix("mcp__team__")
    if short == "delegate":
        return f"Assigns {args.get('agent', '?')}: {args.get('task', '')}"
    if short == "consult":
        return f"Asks {', '.join(args.get('agents', []))}: {args.get('question', '')}"
    if short == "results":
        return f"Waits for {', '.join(args.get('job_ids', []))}"
    if short == "team_members":
        return "Checks who is on the team"
    if short in ("Read", "Glob", "Grep"):
        target = args.get("file_path") or args.get("pattern") or args.get("path") or ""
        return f"{short} {target}"
    return f"{short} {json.dumps(args)[:200]}"


def explain_failure(text: str) -> str:
    low = text.lower()
    if any(w in low for w in ("usage limit", "rate limit", "limit reached", "quota", "429")):
        return "Your Claude plan looks out of usage for now. Wait for it to reset, or lower the manager's effort."
    if any(w in low for w in ("login", "log in", "sign in", "not authenticated", "unauthorized", "401", "invalid api key")):
        return "Claude Code isn't signed in. Open Setup and press Sign in next to Claude Code."
    return ""


class Manager:
    def __init__(self, feed: Feed, settings: dict, team_file: Path, runs_dir: Path):
        self.feed, self.settings, self.team_file, self.runs_dir = feed, settings, team_file, runs_dir
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.session_id: str | None = None
        self.log_dir: Path | None = None
        self.stopping = False
        self.lock = threading.Lock()
        self.after_turn = None   # called with (your message, ok) when a turn ends
        threading.Thread(target=self._tail_jobs, daemon=True).start()

    # -- public ------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def send(self, text: str) -> None:
        project = self.settings.get("project")
        if not project or not Path(project).is_dir():
            raise ValueError("Choose a project folder first.")
        with self.lock:
            if self.busy:
                raise ValueError("The manager is still working. Wait, or press Stop.")
            self.stopping = False
            self.feed.add("you", text=text)
            self.thread = threading.Thread(target=self._turn, args=(text, Path(project)), daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stopping = True
        proc = self.proc
        if proc and proc.poll() is None:
            kill_tree(proc)
            self.feed.add("notice", text="Stopped. The manager and any employees still working were stopped.")

    def new_chat(self) -> None:
        self.stop()
        if self.thread:
            self.thread.join(timeout=10)
        self.session_id, self.log_dir = None, None
        self.feed.add("new_chat")

    # -- one turn ------------------------------------------------------------------
    def command(self, claude: str, project: Path) -> list[str]:
        if self.log_dir is None:
            self.log_dir = self.runs_dir / time.strftime("%Y%m%d-%H%M%S")
            self.log_dir.mkdir(parents=True, exist_ok=True)
        mcp = {"mcpServers": {"team": {
            "command": python_console(),
            "args": [str(ROOT / "mcp_server.py"), "--workspace", str(project),
                     "--team", str(self.team_file), "--log-dir", str(self.log_dir),
                     *[a for name in self.settings.get("bench", []) for a in ("--bench", name)]]}}}
        mcp_file = self.log_dir / "mcp.json"
        mcp_file.write_text(json.dumps(mcp, indent=2), encoding="utf-8")
        cmd = [claude, "-p", "--output-format", "stream-json", "--verbose",
               "--model", self.settings.get("model", "claude-opus-5-5"),
               "--effort", self.settings.get("effort", "high"),
               "--mcp-config", str(mcp_file), "--strict-mcp-config",
               "--allowedTools", ",".join(MANAGER_ALLOWED),
               "--disallowedTools", ",".join(MANAGER_DENIED),
               "--append-system-prompt", self.manager_prompt()]
        if self.session_id:
            cmd += ["--resume", self.session_id]
        return cmd

    @staticmethod
    def manager_prompt() -> str:
        me = personas().get("manager", {})
        return APPEND.format(name=me.get("nickname", "the manager"),
                             personality=me.get("personality", "Calm, warm and decisive."))

    def _turn(self, text: str, project: Path) -> None:
        started = time.time()
        refresh_path()
        claude = shutil.which("claude")
        if not claude:
            self.feed.add("error", text="Claude Code isn't installed. Open Setup to install it.")
            self.feed.add("turn_done", seconds=0, ok=False)
            return
        env = dict(os.environ, MCP_TIMEOUT="120000", MCP_TOOL_TIMEOUT="900000", PYTHONIOENCODING="utf-8")
        self.feed.add("thinking")
        try:
            self.proc = subprocess.Popen(
                self.command(claude, project), cwd=project, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                errors="replace", creationflags=NO_WINDOW, start_new_session=not WINDOWS)
        except OSError as e:
            self.feed.add("error", text=f"Couldn't start Claude Code: {e}")
            self.feed.add("turn_done", seconds=0, ok=False)
            return
        err: list[str] = []
        threading.Thread(target=lambda: err.extend(self.proc.stderr), daemon=True).start()
        try:
            self.proc.stdin.write(text)
            self.proc.stdin.close()
        except OSError:
            pass
        state = {"said": False, "result": None}
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self.handle(json.loads(line), state)
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        code = self.proc.wait()
        result = state["result"]
        ok = code == 0 and result is not None and not result.get("is_error")
        if not ok and not self.stopping:
            detail = "".join(err).strip()[-2500:]
            if result and result.get("is_error"):
                detail = (str(result.get("result") or result.get("subtype") or "") + "\n" + detail).strip()
            hint = explain_failure(detail)
            self.feed.add("error", text=(hint + "\n\n" if hint else "") + (detail or f"Claude Code exited with code {code}."))
        self.feed.add("turn_done", seconds=round(time.time() - started), ok=ok)
        if self.after_turn:
            try:
                self.after_turn(text, ok)
            except Exception as e:
                self.feed.add("notice", text=f"After this turn: {e}")

    def handle(self, ev: dict, state: dict) -> None:
        kind = ev.get("type")
        if ev.get("session_id"):
            self.session_id = ev["session_id"]
        if kind == "system" and ev.get("subtype") == "init":
            for server in ev.get("mcp_servers") or []:
                if server.get("name") == "team" and server.get("status") not in ("connected", None):
                    self.feed.add("error", text=f"The team server didn't start ({server.get('status')}). "
                                                "The manager can't reach the employees this turn.")
        elif kind == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and block.get("text", "").strip():
                    state["said"] = True
                    self.feed.add("manager", text=block["text"])
                elif block.get("type") == "tool_use":
                    args = block.get("input") or {}
                    self.feed.add("tool", name=block.get("name", "").removeprefix("mcp__team__"),
                                  text=tool_summary(block.get("name", ""), args),
                                  args={k: v for k, v in args.items() if k in ("agent", "task", "agents", "question",
                                                                               "job_ids", "file_path", "pattern", "path")})
        elif kind == "result":
            state["result"] = ev
            if not ev.get("is_error") and not state["said"] and str(ev.get("result") or "").strip():
                self.feed.add("manager", text=str(ev["result"]))

    # -- the team's job log ----------------------------------------------------------
    def _tail_jobs(self) -> None:
        current, offset = None, 0
        while True:
            time.sleep(0.5)
            log = self.log_dir / "log.jsonl" if self.log_dir else None
            if log != current:
                current, offset = log, 0
            if not log or not log.exists():
                continue
            try:
                with log.open("rb") as f:
                    f.seek(offset)
                    chunk = f.read()
            except OSError:
                continue
            chunk = chunk[:chunk.rfind(b"\n") + 1]  # only whole lines; the rest comes next time
            offset += len(chunk)
            for line in chunk.decode("utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("kind") == "job_start":
                    self.feed.add("job_start", job=rec["job"], agent=rec.get("agent"), label=rec.get("label"),
                                  mode=rec.get("mode"), brief=rec.get("brief", ""))
                elif rec.get("kind") == "job_done":
                    self.feed.add("job_done", job=rec["job"], agent=rec.get("agent"), ok=rec.get("ok", True),
                                  report=rec.get("report", ""), seconds=rec.get("seconds"))


def kill_tree(proc: subprocess.Popen) -> None:
    """Stops the manager and everything it started (the team server and employees)."""
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=NO_WINDOW, timeout=20)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
