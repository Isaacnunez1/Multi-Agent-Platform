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
import tomllib
from pathlib import Path

from .apps import NO_WINDOW
from qoreteam import apart
from qoreteam.config import personas

from .paths import ROOT, WINDOWS, python_console, refresh_path

TEAM_TOOLS = ["mcp__team__team_members", "mcp__team__delegate", "mcp__team__consult", "mcp__team__results",
              "mcp__team__check_work"]
# The manager plans and checks; employees do the work. It may read, never edit or run.
MANAGER_ALLOWED = TEAM_TOOLS + ["Read", "Glob", "Grep"]
MANAGER_DENIED = ["Edit", "Write", "NotebookEdit", "Bash", "Agent", "Task"]
APPEND = ("You are {name}, the manager, inside the QoreBit desktop app. Your personality: {personality} "
          "The user cannot approve tool permissions here, and you cannot edit files or run commands "
          "yourself: hand all such work to employees with the team tools, cheapest capable employee "
          "first. Call team_members once at the start of a chat (not every turn). Talk to the user like a friendly person, not a "
          "report: short, warm, plain words, no jargon. Call employees by their names and say who did what. "
          "Each employee has a position (their job title) where they excel: give each job to the person "
          "whose position fits it. When someone new joins, they add to the team and never replace anyone. "
          "Be quick: answer simple questions yourself without calling anyone; give a small task to ONE "
          "employee, not several; only bring in more people (or a reviewer) when the job is big or risky; "
          "don't re-check work that already says it passed. Keep delegated tasks short and clear. "
          "Your replies: a few short sentences or a brief list in plain language, saying what was done and "
          "what it means for the user. No code, file dumps or technical detail unless the user asks for "
          "the details; then give them in full.")


class Feed:
    """An append-only list of events the window polls."""

    def __init__(self):
        self.items: list[dict] = []
        self.lock = threading.Lock()
        self.listeners = []   # called with each new event
        self.extra: dict = {}  # added to every event (during a meeting's turn: which meeting)

    def add(self, type_: str, **fields) -> dict:
        with self.lock:
            ev = {"id": len(self.items), "type": type_, "t": time.time(), **self.extra, **fields}
            self.items.append(ev)
        for listen in self.listeners:
            try:
                listen(ev)
            except Exception:
                pass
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
    if short == "check_work":
        return f"Asks {args.get('checker', '?')} to check the work: {'; '.join(args.get('done_means') or [])}"
    if short == "team_members":
        return "Checks who is on the team"
    if short in ("Read", "Glob", "Grep"):
        target = args.get("file_path") or args.get("pattern") or args.get("path") or ""
        return f"{short} {target}"
    return f"{short} {json.dumps(args)[:200]}"


def is_out_of_usage(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in ("usage limit", "hit your limit", "limit reached", "out of usage", "out of extra usage",
                                  "credit balance is too low"))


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
        self.recap = ""       # a chat continued from another computer: what was said there, for Atlas's first turn
        self.chat_start = 0   # where this chat starts in the feed
        self.log_dir: Path | None = None
        self.stopping = False
        self.lock = threading.Lock()
        self.after_turn = None   # called with (your message, ok) when a turn ends
        self.before_turn = None
        self.plan_bench = lambda: []  # employees resting because their plan is used up
        self.prompt_extras = []  # functions adding situation-specific rules (plan balance, say)  # called with your message when a turn starts
        self.reset_hint = None   # returns when Claude's plan resets (epoch seconds), if known
        self.save_settings = lambda: None
        self.room: dict | None = None   # the meeting this turn belongs to: {id, session_id, log_dir, notes}
        self.after_room = None          # called with the room when a meeting's turn ends
        threading.Thread(target=self._tail_jobs, daemon=True).start()

    # -- public ------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def send(self, text: str, shown: str | None = None, room: dict | None = None) -> None:
        """Starts a turn. `shown` is what the window shows as your message (when the text sent to the
        manager wraps it); `room` makes it a meeting's turn, on the meeting's own conversation."""
        project = self.settings.get("project")
        if not project or not Path(project).is_dir():
            raise ValueError("Choose a project folder first.")
        with self.lock:
            if self.busy:
                raise ValueError("The manager is still working. Wait, or press Stop.")
            self.stopping = False
            self.room = room
            self.feed.extra = {"meeting": room["id"]} if room else {}
            self.feed.add("you", text=shown if shown is not None else text)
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
        self.session_id, self.log_dir, self.recap = None, None, ""
        self.chat_start = self.feed.add("new_chat")["id"] + 1

    # -- who runs the team this turn ---------------------------------------------------
    def claude_on_break(self) -> bool:
        return float(self.settings.get("claude_break_until") or 0) > time.time()

    def leader(self) -> str:
        """"claude" normally; "codex" while Claude's plan is out of usage (if ChatGPT is set up)."""
        if self.claude_on_break() and shutil.which("codex"):
            return "codex"
        return "claude"

    def claude_seats(self) -> list[str]:
        try:
            team = tomllib.loads(self.team_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return []
        return [a["name"] for a in team.get("agents", []) if (a.get("cli") or [""])[0] == "claude"]

    def backup_model(self) -> str:
        """The strongest ChatGPT model on the team (the one GPT Extra High uses)."""
        try:
            team = tomllib.loads(self.team_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return ""
        for a in sorted(team.get("agents", []), key=lambda a: -int(a.get("cost", 0))):
            cli = a.get("cli") or []
            if cli[:1] == ["codex"] and "-m" in cli:
                return cli[cli.index("-m") + 1]
        return ""

    def mcp_args(self, project: Path, extra_bench: list[str] = ()) -> list[str]:
        if self.log_dir is None:
            self.log_dir = self.runs_dir / time.strftime("%Y%m%d-%H%M%S")
            self.log_dir.mkdir(parents=True, exist_ok=True)
        benched = [*self.settings.get("bench", []), *self.settings.get("fired", []), *extra_bench, *self.plan_bench()]
        notes = ["--meeting-notes", str(self.room["notes"])] if self.room and self.room.get("notes") else []
        own = ["--apart", str(apart.home())] if apart.home() else []
        return [str(ROOT / "mcp_server.py"), "--workspace", str(project), "--team", str(self.team_file),
                "--log-dir", str(self.log_dir), *[a for name in dict.fromkeys(benched) for a in ("--bench", name)], *own, *notes]

    def codex_command(self, codex: str, project: Path) -> list[str]:
        """GPT as the stand-in manager: same team tools, read-only, no shell of its own."""
        args = self.mcp_args(project, self.claude_seats())   # Claude's people are on break too
        effort = {"low": "low", "medium": "medium", "high": "high"}.get(self.settings.get("effort"), "xhigh")
        cmd = [codex, "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only", "-C", str(project),
               "-c", f"model_reasoning_effort={json.dumps(effort)}",
               "-c", f"mcp_servers.team.command={json.dumps(python_console())}",
               "-c", f"mcp_servers.team.args={json.dumps(args)}",
               "-c", "mcp_servers.team.startup_timeout_sec=120",
               "-c", "mcp_servers.team.tool_timeout_sec=900"]
        model = self.backup_model()
        if model:
            cmd += ["-m", model]
        return cmd + ["-"]

    def backup_prompt(self, text: str) -> str:
        """Codex starts fresh each turn: give it the manager's brief and the chat so far."""
        me = personas().get("manager_backup", {})
        boss = personas().get("manager", {}).get("nickname", "Atlas")
        here = (self.room or {}).get("id")
        said = [e for e in self.feed.since(0 if here else self.chat_start)
                if e["type"] in ("you", "manager") and e.get("meeting") == here][-13:-1]
        history = "\n".join(f"{'USER' if e['type'] == 'you' else 'MANAGER'}: {e.get('text', '')[:1500]}" for e in said)
        brief = APPEND.format(name=me.get("nickname", "the acting manager"),
                              personality=me.get("personality", "Calm, quick and organised."))
        return (f"{brief}{self.extra_rules()} You are standing in for {boss}, the usual manager, whose Claude plan is out of usage "
                "for now; Claude's employees are on break too. You have the team tools (team_members, delegate, "
                "consult, results) and must not edit files or run commands yourself.\n\n"
                + (f"THE CONVERSATION SO FAR:\n{history}\n\n" if history else "") + f"THE USER NOW SAYS:\n{text}")

    # -- one turn ------------------------------------------------------------------
    def _turn(self, text: str, project: Path) -> None:
        room = self.room
        if not room:
            return self._one_turn(text, project)
        chat = (self.session_id, self.log_dir)    # the meeting has a conversation of its own
        self.session_id = room.get("session_id")
        self.log_dir = Path(room["log_dir"]) if room.get("log_dir") else None
        try:
            self._one_turn(text, project)
        finally:
            room["session_id"], room["log_dir"] = self.session_id, str(self.log_dir) if self.log_dir else None
            self.session_id, self.log_dir = chat
            self.room, self.feed.extra = None, {}
            if self.after_room:
                try:
                    self.after_room(room)
                except Exception:
                    pass

    def _one_turn(self, text: str, project: Path) -> None:
        started = time.time()
        refresh_path()
        if self.before_turn:
            try:
                self.before_turn(text)
            except Exception:
                pass
        ok = False
        shown_text = text
        if self.recap and not self.session_id and not self.room:
            text = self.recap + text
        if self.leader() == "claude":
            ok, detail = self._run_claude(text, project)
            if not ok and not self.stopping and is_out_of_usage(detail) and shutil.which("codex"):
                until = (self.reset_hint() if self.reset_hint else None) or time.time() + 3600
                self.settings["claude_break_until"] = until
                self.settings["claude_break_from"] = time.time()
                self.save_settings()
                me, boss = personas().get("manager_backup", {}), personas().get("manager", {})
                self.feed.add("handover", nickname=me.get("nickname", "Nova"), boss=boss.get("nickname", "Atlas"),
                              until=until, look=me.get("look", {}), title=me.get("title", "Acting manager"))
                ok, detail = self._run_codex(text, project)
            elif not ok and not self.stopping:
                self._report(detail)
        else:
            ok, detail = self._run_codex(text, project)
        if not ok and not self.stopping and self.leader() == "codex":
            self._report(detail, backup=True)
        if ok and self.session_id and not self.room:
            self.recap = ""
        text = shown_text
        self.feed.add("turn_done", seconds=round(time.time() - started), ok=ok)
        if self.after_turn:
            try:
                self.after_turn(text, ok)
            except Exception as e:
                self.feed.add("notice", text=f"After this turn: {e}")

    def _report(self, detail: str, backup: bool = False) -> None:
        hint = "" if backup else explain_failure(detail)
        self.feed.add("error", text=(hint + "\n\n" if hint else "") + (detail or "The manager stopped unexpectedly."))

    def _spawn(self, cmd: list[str], project: Path, stdin_text: str):
        env = dict(os.environ, MCP_TIMEOUT="120000", MCP_TOOL_TIMEOUT="900000", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            cmd, cwd=project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, start_new_session=not WINDOWS)
        err: list[str] = []
        threading.Thread(target=lambda: err.extend(self.proc.stderr), daemon=True).start()
        try:
            self.proc.stdin.write(stdin_text)
            self.proc.stdin.close()
        except OSError:
            pass
        return err

    def _run_claude(self, text: str, project: Path) -> tuple[bool, str]:
        claude = shutil.which("claude")
        if not claude:
            return False, "Claude Code isn't installed. Open Settings to install it."
        self.feed.add("thinking")
        try:
            err = self._spawn(self.command(claude, project), project, text)
        except OSError as e:
            return False, f"Couldn't start Claude Code: {e}"
        state = {"said": False, "result": None}
        for line in self.proc.stdout:
            try:
                self.handle(json.loads(line), state)
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        code = self.proc.wait()
        result = state["result"]
        ok = code == 0 and result is not None and not result.get("is_error")
        detail = "".join(err).strip()[-2500:]
        if result and result.get("is_error"):
            detail = (str(result.get("result") or result.get("subtype") or "") + "\n" + detail).strip()
        return ok, detail or ("" if ok else f"Claude Code exited with code {code}.")

    def _run_codex(self, text: str, project: Path) -> tuple[bool, str]:
        codex = shutil.which("codex")
        if not codex:
            return False, "Claude is out of usage and ChatGPT (Codex) isn't set up, so nobody can stand in."
        self.feed.add("thinking", backup=True)
        try:
            err = self._spawn(self.codex_command(codex, project), project, self.backup_prompt(text))
        except OSError as e:
            return False, f"Couldn't start Codex: {e}"
        state = {"said": False, "done": False, "error": ""}
        for line in self.proc.stdout:
            try:
                self.handle_codex(json.loads(line), state)
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        code = self.proc.wait()
        ok = code == 0 and state["done"] and not state["error"]
        return ok, (state["error"] or "".join(err).strip()[-2500:] or ("" if ok else f"Codex exited with code {code}."))

    def handle_codex(self, ev: dict, state: dict) -> None:
        kind, item = ev.get("type"), ev.get("item") or {}
        if kind == "item.completed" and item.get("type") == "agent_message" and str(item.get("text", "")).strip():
            state["said"] = True
            self.feed.add("manager", text=item["text"], backup=True)
        elif kind == "item.started" and item.get("type") == "mcp_tool_call":
            args = item.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            name = str(item.get("tool", ""))
            self.feed.add("tool", name=name, text=tool_summary(name, args),
                          args={k: v for k, v in args.items() if k in ("agent", "task", "agents", "question", "job_ids",
                                                                         "checker", "done_means")})
        elif kind == "turn.completed":
            state["done"] = True
        elif kind == "turn.failed":
            state["error"] = str((ev.get("error") or {}).get("message") or "The stand-in manager stopped.")
        elif kind == "error" and not state["error"]:
            state["error"] = str(ev.get("message") or "")


    def command(self, claude: str, project: Path) -> list[str]:
        mcp = {"mcpServers": {"team": {"command": python_console(), "args": self.mcp_args(project)}}}
        mcp_file = self.log_dir / "mcp.json"
        mcp_file.write_text(json.dumps(mcp, indent=2), encoding="utf-8")
        cmd = [claude, "-p", "--output-format", "stream-json", "--verbose",
               "--model", self.settings.get("model", "claude-opus-5-5"),
               "--effort", self.settings.get("effort", "high"),
               "--mcp-config", str(mcp_file), "--strict-mcp-config",
               "--allowedTools", ",".join(MANAGER_ALLOWED),
               "--disallowedTools", ",".join(MANAGER_DENIED),
               "--append-system-prompt", self.manager_prompt() + self.extra_rules()]
        if self.session_id:
            cmd += ["--resume", self.session_id]
        return apart.claude(cmd)

    def extra_rules(self) -> str:
        """Rules that follow the user's settings."""
        rules = ""
        if self.settings.get("ask_first", True):
            rules += (" Before a BIG request (one that needs more than about three employee jobs, or your most "
                      "expensive employees), first reply with a two-line plan, a rough cost (light, medium or heavy "
                      "use of their plan) and a cheaper option if there is one, then wait for their OK. Small "
                      "requests: just do them.")
            rules += (" Bringing in Fable (Orion) always counts as a big request: say why first and wait "
                      "for their OK, unless they asked for him.")
        if self.settings.get("quality_check", True):
            rules += (" QUALITY CHECK: for any request that will change code, BEFORE handing out the work, write a "
                      "\"Done means:\" list in your reply: 2 to 6 short lines that must be true when it's finished, each "
                      "one checkable (tests pass, the page builds, the form rejects an empty email). Put the same list "
                      "in the brief. When the work is back, call check_work with a DIFFERENT employee from whoever "
                      "built it (a cheaper one is fine) and that same list. QoreBit runs the checks itself and shows the "
                      "user a card with the proof, so never claim a line passed unless check_work says so. If lines "
                      "fail, send the fix back to whoever built it and check again (at most two rounds). End your "
                      "reply with one line: \"Quality check: <name> checked it: <n> of <m> pass<, what failed or "
                      "couldn't be checked>\". Skip all of this for answers, plans, docs and text-only changes.")
        rules += (" DECISIONS: when the user and the team settle a BIG choice (an approach, a tool or library, a design "
                  "direction, what is in or out of scope), write it on its own line as \"Decision: <the choice> — Why: "
                  "<the reason>\". The app saves these as the project's decision history. Not for small, routine choices.")
        for extra in self.prompt_extras:
            try:
                rules += extra() or ""
            except Exception:
                pass
        return rules

    @staticmethod
    def manager_prompt() -> str:
        me = personas().get("manager", {})
        return APPEND.format(name=me.get("nickname", "the manager"),
                             personality=me.get("personality", "Calm, warm and decisive."))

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
                                                                               "job_ids", "file_path", "pattern", "path", "checker",
                                                                               "done_means")})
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
                elif rec.get("kind") == "check":
                    self.feed.add("check", agent=rec.get("agent"), task=rec.get("task", ""),
                                  lines=rec.get("lines", []), counts=rec.get("counts", {}))
                elif rec.get("kind") == "job_done":
                    self.feed.add("job_done", job=rec["job"], agent=rec.get("agent"), ok=rec.get("ok", True),
                                  report=rec.get("report", ""), seconds=rec.get("seconds"),
                                  handoff=rec.get("handoff", ""))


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
