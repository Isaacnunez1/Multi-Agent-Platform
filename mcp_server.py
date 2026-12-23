"""Lets the AI app you chat with lead the team, on your subscriptions.

The app you chat with (Claude Code, Codex, or any app that supports MCP servers) becomes
the lead. This server gives it tools to hand work to the other AIs, which run as their
own command-line apps in the same project folder:

    team_members()                  who is on the team
    delegate(agent, task)           start an assignment; returns a job id at once
    consult(agents, question)       ask several teammates the same question; returns job ids
    results(job_ids, wait_seconds)  wait for jobs and collect their reports

Jobs run in the background, so the lead can start several in parallel and long
assignments never hit a tool-call time limit. `python run.py link <folder>` sets it up.
"""

import argparse
import asyncio
import itertools
import json
import re
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from qoreteam import apart
from qoreteam import config as cfg
from qoreteam import checker as checker_mod
from qoreteam.team import Team

HERE = Path(__file__).parent

GUIDE = """You are the manager (the CEO) of a team of AI employees working in this project folder.
Your own time is the most expensive on the team. Spend it on what only you can do: understanding
what the user wants, planning, splitting the work, choosing who does what, making the hard
calls, and checking the result. Hand everything else down.

Choosing who does a job:
- team_members lists every employee, cheapest first, with a cost (1 = cheapest), the
  subscription it draws from, and what it is good at.
- Give each job to the CHEAPEST employee who can do it well:
  * reading and searching the codebase, summarising, finding where things are, docs,
    formatting, simple or mechanical edits -> the cheapest tier
  * looking things up online (rules, docs, prices, news): Claude and ChatGPT employees can
    search and read the web -> the cheapest tier; ask them to give the links they used
  * everyday features, bug fixes, tests, ordinary reviews -> a middle tier
  * hard design, tricky debugging, security-sensitive or subtle code -> a top tier
- If a cheap employee's work comes back weak, send it back once with clearer
  instructions, then move the job up a tier. Don't start at the top "to be safe".
- The very top tier (Fable, "Orion") is a RESERVE: several times the cost of Opus per job, and
  slow. Call him only when Opus or GPT Extra High already tried and came back weak, for one
  large, high-stakes design where a mistake would be costly, or when the user asks for him.
  Never for routine work, reading, reviews or small fixes. Prepare one complete brief (what
  was tried, what failed, the files involved) so he solves it in one go. When you report,
  say that you brought Orion in and why.
- Spread work across subscriptions: work done on another plan doesn't use up your own.
  If an employee reports a usage limit, give the job to someone on another plan.
- Don't do grunt work yourself: don't read dozens of files, write boilerplate or run tests
  when an employee can. Ask a cheap employee for a summary instead of reading it all.

How to hand out work:
- Every finished assignment ends with a "Handoff:" note (done / left / watch out). The notes are
  saved in the project and handed to the next employee automatically; read them in reports, and
  pass anything that matters on when you brief someone.
- delegate gives one employee a complete, self-contained assignment and returns a job id
  at once. Start several in one turn for independent pieces (never two that edit the same file).
- consult asks several employees the same question (options, a second opinion, a challenge
  to your plan).
- results waits for jobs and returns their reports; call it again for jobs still running.
- Employees see nothing of this conversation: every brief carries file paths, constraints,
  how to build/test, and the report you want back.
- Check results in proportion to risk: spot-check routine work, read critical changes
  closely, or have a cheaper employee review it and judge their findings.
- check_work checks finished code work against its "done means..." list, run by a teammate who
  didn't build it. Pass and fail come with proof QoreBit recorded itself; trust them over reports.
Employees have names (shown in quotes in team_members, e.g. Haiku Scout "Daniel"). Use the
employee's id (e.g. Haiku Scout) in delegate and consult, but call them by name when you talk to
the user ("I asked Daniel to look around"). When you report to the user, say who did what.
Each employee also has a position (their job title, e.g. Reviewer, Debugger, Scout): the kind
of work they excel at. Prefer the employee whose position fits the job. New hires ADD to the
team: when someone new appears in team_members, find work that suits their position, and keep
using everyone else as before. Nobody is ever replaced."""


class JobBoard:
    def __init__(self, team: Team):
        self.team = team
        self.pool = ThreadPoolExecutor(max_workers=16)
        self.jobs: dict[str, dict] = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()
        self.workspace: Path | None = None

    def start(self, agent: str, kind: str, text: str, brief: str | None = None, fn=None) -> str:
        worker = self.team.workers[agent]
        with self.lock:
            job_id = f"job-{next(self.ids)}"
        fn = fn or (worker.run if kind == "delegate" else worker.answer)
        say = self.team.console.say
        console = self.team.console
        say("Lead", f"-> {worker.label} [{job_id}]: {' '.join((brief or text).split())[:300]}", kind)
        console.record(kind="job_start", job=job_id, agent=agent, label=worker.label, mode=kind, brief=brief or text)
        started = time.time()

        def work() -> str:
            try:
                report = fn(text)
            except Exception as e:
                console.record(kind="job_done", job=job_id, agent=agent, ok=False,
                               report=f"Failed: {type(e).__name__}: {e}", seconds=round(time.time() - started))
                raise
            say(agent, f"[{job_id}] done: {' '.join(report.split())[:500]}", "report")
            note = parse_handoff(report) if kind == "delegate" else ""
            if note and self.workspace:
                save_handoff(self.workspace, worker.label, brief or text, note)
            console.record(kind="job_done", job=job_id, agent=agent, ok=True, report=report, handoff=note,
                           seconds=round(time.time() - started))
            return report

        self.jobs[job_id] = {"agent": agent, "kind": kind, "started": time.time(),
                             "future": self.pool.submit(work)}
        return job_id

    def report(self, job_id: str) -> str:
        job = self.jobs.get(job_id)
        if not job:
            return f"## {job_id}\nUnknown job id."
        future: Future = job["future"]
        head = f"## {job_id} ({job['agent']}, {job['kind']})"
        if not future.done():
            return f"{head}\nStill running ({int(time.time() - job['started'])}s so far). Call results again later."
        try:
            return f"{head}\n{future.result()}"
        except Exception as e:
            return f"{head}\nFailed: {type(e).__name__}: {e}"


HANDOFF_FILE = Path(".qorebit") / "handoffs.jsonl"
HANDOFF_RE = re.compile(r"^[\s*#>_]*handoff\**\s*:\**\s*$", re.I | re.M)


def parse_handoff(report: str) -> str:
    """The "Handoff:" block at the end of an employee's report ("" when there is none)."""
    found = list(HANDOFF_RE.finditer(report or ""))
    if not found:
        return ""
    lines = [l.rstrip() for l in report[found[-1].end():].strip().splitlines()]
    return "\n".join(l for l in lines if l.strip())[:1200]


def save_handoff(workspace: Path, agent: str, brief: str, note: str) -> None:
    if not note:
        return
    path = workspace / HANDOFF_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "agent": agent, "task": " ".join(brief.split())[:200],
                                "note": note}) + "\n")
    except OSError:
        pass


def recent_handoffs(workspace: Path, n: int = 5) -> list[dict]:
    try:
        lines = (workspace / HANDOFF_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-n:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def with_handoffs(workspace: Path, text: str) -> str:
    """Each assignment starts with the last few handoff notes teammates left in this project."""
    notes = recent_handoffs(workspace)
    if not notes:
        return text
    lines = "\n\n".join(f"{h['agent']} ({time.strftime('%b %d %H:%M', time.localtime(h['t']))}), on: {h['task']}\n{h['note']}"
                          for h in notes)
    return ("NOTES LEFT BY TEAMMATES WHO WORKED HERE BEFORE YOU (newest last). Read them before you start; "
            "they may save you time or warn you of a trap:\n" + lines + "\n\n---\n\n" + text)


MEMORY = """THIS IS A TEAM MEETING. Here is the meeting's memory: everything said in it so far, by the
user, the manager and your teammates (you are {me}). Use it: build on what was said, keep your
earlier positions unless you've changed your mind (then say so), and don't repeat points already made.
--- meeting memory ---
{notes}
--- end of memory ---

"""


def with_memory(notes: Path | None, me: str, text: str) -> str:
    """In a meeting, every teammate is handed the meeting's memory along with the question."""
    if not notes:
        return text
    try:
        kept = notes.read_text(encoding="utf-8")
    except OSError:
        return text
    if len(kept) > 24000:     # the start (topic, goal) and the most recent discussion
        kept = kept[:2000] + "\n…\n" + kept[-22000:]
    return MEMORY.format(me=me, notes=kept.strip()) + text


def build(workspace: Path, team_file: Path, log_dir: Path | None = None,
          bench: list[str] | None = None, notes: Path | None = None) -> tuple[MCPServer, JobBoard]:
    conf = cfg.load(team_file, bench or [])
    log_dir = log_dir or HERE / "runs" / time.strftime("%Y%m%d-%H%M%S")
    team = Team(conf, workspace, log_dir, stream=sys.stderr)
    # API teammates' commands can't ask you here (stdout/stdin belong to the protocol).
    if conf.commands == "ask":
        team.workspace.approve = lambda who, command: False
    board = JobBoard(team)
    board.workspace = workspace
    server = MCPServer(name="team", instructions=GUIDE)
    names = list(team.workers)

    nicknames = {s.nickname.lower(): s.name for s in conf.workers if s.nickname}

    def resolve(agent: str) -> str:
        """Accepts an employee's id ("Haiku Scout"), name ("Daniel") or both ('Haiku Scout "Daniel"')."""
        agent = agent.strip()
        if agent in team.workers:
            return agent
        base = agent.split('"')[0].split("(")[0].split(",")[0].strip()
        if base in team.workers:
            return base
        nick = agent.split(",")[0].strip().strip('"').lower()
        return nicknames.get(nick, nicknames.get(agent.strip('"').lower(), agent))

    def check(agents: list[str]) -> str | None:
        unknown = [a for a in agents if a not in team.workers]
        if unknown:
            return f"Unknown teammate(s) {unknown}. Available: {', '.join(names) or 'none'}."
        return None

    @server.tool()
    def team_members() -> str:
        """List the teammates you can delegate to, what each is good at, and who is unavailable."""
        lines = [team.roster]
        if conf.skipped:
            lines.append("Unavailable: " + "; ".join(conf.skipped))
        return "\n".join(lines)

    @server.tool()
    def delegate(agent: str, task: str) -> str:
        """Give one teammate a complete, self-contained assignment. Returns a job id immediately;
        collect the report with results. Start several for independent pieces of work."""
        agent = resolve(agent)
        problem = check([agent])
        if problem:
            return problem
        job_id = board.start(agent, "delegate", with_handoffs(workspace, with_memory(notes, agent, task)), task)
        return f"Started {job_id} for {agent}. Collect it with results([\"{job_id}\"])."

    @server.tool()
    def consult(agents: list[str], question: str) -> str:
        """Ask several teammates the same question at once (they read but change nothing).
        Include the code or context they need. Returns job ids; collect answers with results."""
        agents = [resolve(a) for a in agents]
        problem = check(agents)
        if problem:
            return problem
        ids = [board.start(a, "consult", with_memory(notes, a, question), question) for a in dict.fromkeys(agents)]
        return f"Asked {', '.join(agents)}: jobs {ids}. Collect the answers with results({ids})."

    @server.tool()
    def check_work(checker: str, task: str, summary: str, done_means: list[str]) -> str:
        """Check finished work before you tell the user it's done. checker: a teammate who did NOT
        work on it (a cheaper one is fine). task: what the user asked for. summary: what the team says
        it did. done_means: 2-8 short lines that must be true, each checkable (the same list you
        wrote before the work started). The checker proposes a command per line, QoreBit runs it
        and records the real output, and each line comes back pass, fail or couldn't check, with
        that proof. Returns a job id; collect the card with results."""
        checker = resolve(checker)
        problem = check([checker])
        if problem:
            return problem
        builders = {j["agent"] for j in board.jobs.values() if j["kind"] == "delegate"}
        if checker in builders:
            return (f"{checker} worked on this, so they can't check it. Pick a teammate who didn't: "
                    f"{', '.join(n for n in names if n not in builders) or 'nobody else is free'}.")
        worker = team.workers[checker]
        who = worker.who if hasattr(worker, "who") else checker
        call = worker.call if hasattr(worker, "call") else worker.answer

        def run_check(_text: str) -> str:
            card = checker_mod.check(call, who, workspace, task, summary, done_means)
            team.console.record(kind="check", agent=checker, task=" ".join(task.split())[:300], **card)
            return checker_mod.report(card, who)

        lines = "; ".join(str(l) for l in done_means)[:200]
        return board.start(checker, "check", lines, "Checking the work: " + lines, fn=run_check) + \
            " started. Collect the card with results."

    @server.tool()
    async def results(job_ids: list[str], wait_seconds: int = 240) -> str:
        """Wait up to wait_seconds (max 600) for the given jobs, then return each finished report
        and the status of any still running."""
        deadline = time.monotonic() + max(0, min(wait_seconds, 600))
        while time.monotonic() < deadline:
            jobs = [board.jobs.get(j) for j in job_ids]
            if all(j is None or j["future"].done() for j in jobs):
                break
            await asyncio.sleep(1)
        return "\n\n".join(board.report(j) for j in job_ids)

    return server, board


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", default=".", help="Project folder (default: current folder)")
    parser.add_argument("--team", default=str(HERE / "team.toml"))
    parser.add_argument("--log-dir", help="Where to write log.jsonl (default: runs/<time> next to this file)")
    parser.add_argument("--bench", action="append", default=[], help="An employee on a break (repeatable)")
    parser.add_argument("--meeting-notes", help="In a team meeting: the meeting's memory, given to every teammate")
    parser.add_argument("--apart", help="Set by the QoreBit app: its data folder, with its own GitHub sign-in")
    args = parser.parse_args()
    if args.apart:
        apart.use(Path(args.apart), refresh=False)
    server, _ = build(Path(args.workspace).resolve(), Path(args.team), Path(args.log_dir) if args.log_dir else None,
                      args.bench, Path(args.meeting_notes) if args.meeting_notes else None)
    server.run("stdio")


if __name__ == "__main__":
    main()
