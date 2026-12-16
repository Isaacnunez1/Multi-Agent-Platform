"""The team: a lead that plans and delegates, and workers that each run on their own AI.

Every agent works in the same folder with the same tools. The lead hands out work with
`delegate` (several at once run in parallel) and asks for opinions with `consult`
(a quick roundtable: each named agent answers the same question, no tools).
"""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .cli import CliAgent
from .config import Seat, TeamConfig
from .models import Call, ToolSpec, make_model
from .tools import WORKSPACE_TOOLS, Workspace, clip, validate

COLORS = ["\033[94m", "\033[93m", "\033[92m", "\033[96m", "\033[91m", "\033[97m"]
LEAD_COLOR, GREY, RESET = "\033[95m", "\033[90m", "\033[0m"

SHARED_RULES = """You are {name}, one member of a software team of different AI models working in one shared folder (the workspace). Your teammates share the files, not your conversation.
Your job on this team: {about}

Rules:
- Work only through your tools; paths are relative to the workspace root.
- Read before you change. Keep changes small and in the style of the surrounding code.
- Never invent results: report only what you saw in tool output.
- When you finish an assignment, reply with a short report that stands on its own. Its first line is "Summary: " and one or two plain sentences. Then, briefly: files you touched (by path), what you ran and its result, anything still open. No pasted code or long quotes."""

LEAD_RULES = """
You are the lead and the only one who talks to the user. Your team:
{roster}

How you work:
1. Read enough of the workspace to plan. Break the task into self-contained pieces.
2. Before a big or risky change, you may `consult` teammates for options or a challenge to your plan.
3. `delegate` pieces to the teammate best suited. Several delegate calls in one turn run in parallel, so do that for independent pieces (never two that edit the same file). Every brief must carry the file paths, constraints, how to build/test, and the report you want back: teammates see nothing else.
4. Check every report against the code yourself before you rely on it. Send review findings back for fixes, then have tests re-run.
5. Do small fixes (a few lines) yourself.
6. If the workspace is a git repository, do the work on a new branch named team/<short-topic>; commit when done. Do not push unless the user asked.
7. If a teammate fails or its AI is unavailable, give the piece to another teammate.
8. End with a final answer for the user: what changed and why, files touched, tests run and results, review findings and how each was handled, open issues."""


class Console:
    """Colored, thread-safe output plus a JSONL log of everything said and done."""

    def __init__(self, log_dir: Path, stream=None):
        self.stream = stream or sys.stdout  # the MCP server prints to stderr: stdout is its protocol
        self.lock = threading.Lock()
        self.ask_lock = threading.Lock()
        self.colors: dict[str, str] = {}
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir = log_dir
        self.log_file = (log_dir / "log.jsonl").open("a", encoding="utf-8")

    def color(self, who: str) -> str:
        if who not in self.colors:
            self.colors[who] = COLORS[len(self.colors) % len(COLORS)]
        return self.colors[who]

    def say(self, who: str, text: str, kind: str = "message", color: str | None = None) -> None:
        with self.lock:
            c = color or self.color(who.split(" #")[0])
            print(f"{c}[{who}]{RESET} {text}", flush=True, file=self.stream)
            self.log_file.write(json.dumps({"t": time.time(), "who": who, "kind": kind, "text": text}) + "\n")
            self.log_file.flush()

    def record(self, **fields) -> None:
        """Writes a structured event to the log only (the desktop app reads these)."""
        with self.lock:
            self.log_file.write(json.dumps({"t": time.time(), **fields}) + "\n")
            self.log_file.flush()

    def approve(self, who: str, command: str) -> bool:
        with self.ask_lock, self.lock:
            print(f"\n\033[91m{who} wants to run:\033[0m {command}")
            ok = input("  Allow? [y/N] ").strip().lower() in ("y", "yes")
            self.log_file.write(json.dumps({"t": time.time(), "who": who, "kind": "approval",
                                            "text": command, "allowed": ok}) + "\n")
            return ok


def short(text: str, n: int = 500) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n] + " ..."


class Agent:
    def __init__(self, team: "Team", seat: Seat, system: str, extra_tools: list[ToolSpec] = ()):
        self.team, self.seat, self.system = team, seat, system
        self.tool_specs = [ToolSpec(n, WORKSPACE_TOOLS[n]["description"], WORKSPACE_TOOLS[n]["schema"])
                           for n in seat.tools] + list(extra_tools)
        self.model = self.new_model()
        self.lock = threading.Lock()
        self.copies = 0

    def new_model(self, tools: bool = True):
        s = self.seat
        return make_model(s.provider, s.model, self.system, self.tool_specs if tools else [], s.effort)

    @property
    def label(self) -> str:
        return f"{self.seat.name} ({self.seat.provider.name})"

    def run(self, task: str) -> str:
        """Do an assignment. The agent keeps its conversation between assignments; if it is
        already busy (parallel delegations), a fresh copy of it takes the extra one."""
        if self.lock.acquire(blocking=False):
            try:
                return self.work(self.model, task, self.seat.name)
            finally:
                self.lock.release()
        with self.team.copy_lock:
            self.copies += 1
            name = f"{self.seat.name} #{self.copies + 1}"
        return self.work(self.new_model(), task, name)

    def answer(self, question: str) -> str:
        """Roundtable answer: a fresh conversation with no tools."""
        model = self.new_model(tools=False)
        model.user(question)
        turn = model.step()
        return turn.text or turn.note or "(no answer)"

    def work(self, model, task: str, name: str) -> str:
        console = self.team.console
        try:
            model.user(task)
            for _ in range(self.team.config.max_steps):
                turn = model.step()
                if turn.note:
                    console.say(name, turn.note, "note", GREY)
                if turn.text and turn.calls:
                    console.say(name, short(turn.text, 800))
                if not turn.calls:
                    return turn.text or turn.note or "(no report)"
                model.results(self.team.execute(self, name, turn.calls))
            model.user("You have reached the step limit for this assignment. Stop now and report "
                       "what you finished, what is left, and the state of the files.")
            return model.step().text or "(stopped at the step limit, no report)"
        except Exception as e:  # a provider outage or bad key must not sink the whole team
            console.say(name, f"failed: {type(e).__name__}: {short(e, 400)}", "error", "\033[91m")
            return f"{name} could not finish because its AI returned an error: {type(e).__name__}: {short(e, 400)}"


def roster_lines(seats: list[Seat]) -> list[str]:
    lines = []
    for s in seats:
        plan = f"; uses {s.plan}" if s.plan else ""
        called = f' "{s.nickname}"' if s.nickname else ""
        called += f", position: {s.title}" if s.title else ""
        if s.cli:
            access = "read-only" if s.read_only else "can edit files"
            lines.append(f"{s.name}{called} (cost {s.cost}{plan}; {s.cli[0]} app; {access}): {s.about}")
        else:
            lines.append(f"{s.name}{called} (cost {s.cost}{plan}; {s.engine}; tools: {', '.join(s.tools)}): {s.about}")
    return lines


class Team:
    def __init__(self, config: TeamConfig, workspace: Path, log_dir: Path, stream=None):
        self.config = config
        self.console = Console(log_dir, stream)
        self.workspace = Workspace(workspace, config.commands, self.console.approve)
        self.copy_lock = threading.Lock()

        self.workers = {s.name: CliAgent(s, self.workspace.root, self.console.say) if s.cli
                        else Agent(self, s, SHARED_RULES.format(name=s.name, about=s.about))
                        for s in config.workers}
        names = list(self.workers)
        self.roster = roster = "\n".join(f"- {line}" for line in roster_lines(config.workers)) \
            or "- (no teammates available: do the work yourself)"
        self.lead = None
        if config.lead is None:  # subscription mode: the app you chat with is the lead
            return
        lead_tools = []
        if names:
            lead_tools = [
                ToolSpec("delegate", "Give a teammate an assignment and get its report back. Several delegate calls in one turn run in parallel.",
                         {"type": "object", "additionalProperties": False, "required": ["agent", "task"],
                          "properties": {"agent": {"type": "string", "enum": names},
                                         "task": {"type": "string", "description": "A complete, self-contained brief."}}}),
                ToolSpec("consult", "Ask several teammates the same question at once and get each one's answer (they answer from what you tell them; no tools). Good for options, second opinions and challenging a plan.",
                         {"type": "object", "additionalProperties": False, "required": ["agents", "question"],
                          "properties": {"agents": {"type": "array", "items": {"type": "string", "enum": names}},
                                         "question": {"type": "string", "description": "Include any code or context they need."}}}),
            ]
        lead = config.lead
        self.lead = Agent(self, lead,
                          SHARED_RULES.format(name=lead.name, about=lead.about) + LEAD_RULES.format(roster=roster),
                          lead_tools)
        self.console.colors[lead.name] = LEAD_COLOR

    # -- tool dispatch ----------------------------------------------------------------
    def execute(self, agent: Agent, name: str, calls: list[Call]) -> list[tuple[Call, str, bool]]:
        """Runs one turn's tool calls side by side and returns results in call order."""
        # A fresh pool per turn: delegated agents run their own turns inside these threads,
        # so a shared fixed-size pool could fill up with callers waiting on themselves.
        with ThreadPoolExecutor(max_workers=max(1, len(calls))) as pool:
            futures = [pool.submit(self.execute_one, agent, name, c) for c in calls]
            return [(c, *f.result()) for c, f in zip(calls, futures)]

    def execute_one(self, agent: Agent, name: str, call: Call) -> tuple[str, bool]:
        c = self.console
        if call.name == "delegate" and agent is self.lead:
            problem = validate(self.lead.tool_specs[-2].schema, call.args)
            if problem:
                return f"Invalid delegate call: {problem}", True
            worker = self.workers[call.args["agent"]]
            c.say(name, f"-> {worker.label}: {short(call.args['task'])}", "delegate")
            report = worker.run(call.args["task"])
            c.say(worker.seat.name, f"report: {short(report, 1500)}", "report")
            return clip(report), False
        if call.name == "consult" and agent is self.lead:
            problem = validate(self.lead.tool_specs[-1].schema, call.args)
            if problem:
                return f"Invalid consult call: {problem}", True
            asked = [self.workers[n] for n in dict.fromkeys(call.args["agents"])]
            c.say(name, f"asks {', '.join(w.seat.name for w in asked)}: {short(call.args['question'])}", "consult")

            def one(w: Agent) -> str:
                try:
                    text = w.answer(call.args["question"])
                except Exception as e:
                    text = f"(no answer: {type(e).__name__}: {short(e, 300)})"
                c.say(w.seat.name, f"says: {short(text, 1000)}", "answer")
                return f"## {w.label}\n{text}"
            with ThreadPoolExecutor(max_workers=len(asked) or 1) as pool:
                return clip("\n\n".join(pool.map(one, asked))), False

        if call.name in WORKSPACE_TOOLS:
            shown = call.args.get("command") or call.args.get("path") or "" if isinstance(call.args, dict) else ""
            c.say(name, f"{GREY}{call.name} {short(shown, 160)}{RESET}", "tool")
        return self.workspace.call(name, agent.seat.tools, call.name, call.args)

    def ask(self, task: str) -> str:
        if self.lead is None:
            raise RuntimeError('team.toml has no API lead (role = "lead"); in subscription mode, '
                               "chat with the team through your AI app instead (see README)")
        answer = self.lead.run(task)
        self.console.say(self.lead.seat.name, answer, "final")
        (self.console.log_dir / "summary.md").write_text(answer + "\n")
        return answer
