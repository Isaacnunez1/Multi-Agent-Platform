"""Give the team a task on a GitHub repo and watch them collaborate.

    python run.py --repo https://github.com/you/project "Add a --dry-run flag to the CLI"
    python run.py --session sesn_... "Also update the README"     # follow up in a session

The Lead Engineer plans, delegates to Coder / Reviewer / Tester, checks their work,
pushes a claude/<topic> branch and writes outputs/summary.md. You see every hand-off
live, approve any tool call the server holds for you, and can type follow-ups after.
"""

import argparse
import os
import sys
import threading
from pathlib import Path

import anthropic

from setup_team import load_state

client = anthropic.Anthropic()
print_lock = threading.Lock()
answer_lock = threading.Lock()  # one approval prompt on screen at a time

# Starter rubric for the outcome grader. Tune it to how your team defines "done".
RUBRIC = """# Definition of done (starter - tune these criteria)
- The requested change is implemented completely; nothing asked for is missing or stubbed (no TODOs, placeholders or commented-out code left behind).
- The project still builds / imports cleanly after the change.
- Tests cover the new or changed behavior, and the test run shown in the transcript passes.
- A Reviewer pass was done on the changed files, and every blocker or major finding is either fixed or explained.
- The work is committed on a branch named claude/<topic> and pushed; main/master is untouched.
- /mnt/session/outputs/summary.md exists and lists: what changed and why, files touched, tests run with results, review findings and how each was handled, open issues.
"""

COLORS = {"Lead Engineer": "\033[95m", "Coder": "\033[94m", "Reviewer": "\033[93m",
          "Tester": "\033[92m", "system": "\033[90m"}
RESET = "\033[0m"


def say(who: str, text: str) -> None:
    color = COLORS.get(who, "\033[96m")
    with print_lock:
        print(f"{color}[{who}]{RESET} {text}", flush=True)


def text_of(content) -> str:
    return "\n".join(getattr(b, "text", "") for b in content or [] if getattr(b, "type", "") == "text").strip()


def short(text: str, limit: int = 600) -> str:
    text = " ".join(text.split()) if len(text) > limit else text
    return text if len(text) <= limit else text[:limit] + " ..."


def dollars(money) -> str:
    return f"${int(money.amount) / 100:.2f}" if money else "?"


class Watcher:
    """Follows one session: prints events, answers held tool calls, reconnects if the
    stream drops, and returns when the team's turn is over."""

    def __init__(self, session_id: str, unattended: bool):
        self.session_id = session_id
        self.unattended = unattended
        self.seen: set[str] = set()
        self.answered: set[str] = set()
        self.threads: dict[str, str] = {}  # thread id -> agent name
        self.open_runs: set[str] = set()
        # Only an idle that comes after our latest message ends the turn; idles from
        # earlier turns (seen when reading history) don't count.
        self.armed = False

    # -- tool approvals -------------------------------------------------------------
    def confirm(self, event) -> None:
        who = self.threads.get(event.session_thread_id or "", "Lead Engineer")
        detail = short(str(event.input), 400)
        if self.unattended:
            allow = False
            say("system", f"Denied {who}'s held {event.name} call (unattended mode): {detail}")
        else:
            with answer_lock, print_lock:
                print(f"\n\033[91m{who} wants to run {event.name}:\033[0m {detail}")
                reason = getattr(getattr(event, "evaluation", None), "reason", None)
                if reason:
                    print(f"  (held because: {reason})")
                allow = input("  Allow? [y/N] ").strip().lower() in ("y", "yes")
        client.with_options(max_retries=20).beta.sessions.events.send(
            self.session_id,
            events=[{"type": "user.tool_confirmation", "tool_use_id": event.id,
                     "result": "allow" if allow else "deny"}],
        )

    # -- event display -------------------------------------------------------------
    def handle(self, event) -> str | None:
        """Returns 'done', 'budget' or 'failed' when the turn is over, else None."""
        if event.id in self.seen:
            return None
        self.seen.add(event.id)
        t = event.type

        if t in ("user.message", "user.define_outcome"):
            self.armed = True
        elif t == "agent.message":
            say("Lead Engineer", text_of(event.content))
        elif t == "agent.tool_use":
            if event.evaluated_permission == "ask" and event.id not in self.answered:
                self.answered.add(event.id)
                threading.Thread(target=self.confirm, args=(event,), daemon=True).start()
            elif not event.session_thread_id:
                args = event.input.get("command") or event.input.get("file_path") or event.input.get("pattern") or ""
                say("Lead Engineer", f"\033[90m{event.name} {short(str(args), 160)}{RESET}")
        elif t == "session.thread_created":
            self.threads[event.session_thread_id] = event.agent_name
            run = " (workflow run)" if event.workflow_run_id else ""
            say("system", f"{event.agent_name} joined{run}")
        elif t == "agent.thread_message_sent":
            say("Lead Engineer", f"-> {event.to_agent_name or 'lead'}: {short(text_of(event.content))}")
        elif t == "agent.thread_message_received":
            say(event.from_agent_name or "agent", f"reports: {short(text_of(event.content), 1500)}")
        elif t == "workflow_run.created":
            self.open_runs.add(event.workflow_run_id)
            phases = ", ".join(p.name for p in event.phases or [])
            say("system", f"Workflow run started: {event.name}" + (f" (phases: {phases})" if phases else ""))
        elif t == "workflow_run.status_ended":
            self.open_runs.discard(event.workflow_run_id)
            say("system", f"Workflow run ended: {event.result.type}")
        elif t == "workflow_run.error":
            say("system", f"Workflow run error: {event.error.message}")
        elif t == "span.outcome_evaluation_end":
            say("system", f"Grader (iteration {event.iteration + 1}): {event.result} - {short(event.explanation or '', 800)}")
        elif t == "session.error":
            say("system", f"Error: {getattr(getattr(event, 'error', None), 'message', event)}")
        elif t == "session.status_idle" and self.armed:
            reason = event.stop_reason.type
            if reason == "end_turn" and not self.open_runs:
                return "done"
            if reason == "budget_reached":
                return "budget"
            if reason == "retries_exhausted":
                return "failed"
        elif t == "session.status_terminated":
            return "failed"
        return None

    def finish(self, result: str | None) -> str | None:
        if result:
            self.armed = False
        return result

    def follow(self) -> str:
        """Open the stream first, then read history (so nothing slips between), then
        follow live. Reconnects until the turn ends."""
        while True:
            try:
                with client.beta.sessions.events.stream(self.session_id) as stream:
                    for event in client.beta.sessions.events.list(self.session_id):
                        if result := self.handle(event):  # the turn ended while we were away
                            return self.finish(result)
                    for event in stream:
                        if result := self.handle(event):
                            return self.finish(result)
            except anthropic.APIConnectionError as error:
                say("system", f"Stream dropped ({error}); reconnecting...")
            except anthropic.APIStatusError as error:
                if error.status_code < 500 and error.status_code not in (408, 409, 429):
                    raise
                say("system", f"Stream error {error.status_code}; reconnecting...")


def send(session_id: str, events: list[dict]) -> None:
    client.beta.sessions.events.send(session_id, events=events)


def download_outputs(session_id: str) -> None:
    out_dir = Path("outputs") / session_id
    files = client.beta.files.list(scope_id=session_id, betas=["managed-agents-2026-04-01"])
    got = 0
    for f in files.data:
        if not f.downloadable:
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        client.beta.files.download(f.id).write_to_file(out_dir / f.filename)
        got += 1
    if got:
        say("system", f"Saved {got} output file(s) to {out_dir}/")


def report(session_id: str) -> None:
    session = client.beta.sessions.retrieve(session_id)
    cost = dollars(getattr(session.usage, "list_cost", None))
    say("system", f"Session cost so far (list price): {cost}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", help="What the team should do")
    parser.add_argument("--repo", action="append", default=[], help="GitHub repo URL (repeatable)")
    parser.add_argument("--branch", help="Branch to check out (default: the repo's default branch)")
    parser.add_argument("--budget", type=float, default=20.0, help="Hard spend cap in USD (default 20)")
    parser.add_argument("--chat", action="store_true", help="Send the task as a plain message, with no graded definition of done")
    parser.add_argument("--session", help="Continue an existing session with a follow-up")
    parser.add_argument("--unattended", action="store_true", help="Deny held tool calls instead of asking")
    args = parser.parse_args()

    state = load_state()
    if not state.get("agents", {}).get("lead"):
        sys.exit("No team yet: run `python setup_team.py` first.")

    if args.session:
        session_id = args.session
        kickoff = [{"type": "user.message", "content": [{"type": "text", "text": args.task}]}]
    else:
        if not args.repo:
            sys.exit("Give at least one --repo (or --session to continue one).")
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            sys.exit("Set GITHUB_TOKEN to a GitHub token with Contents: read and write on the repo(s).")
        resources = []
        for url in args.repo:
            res = {"type": "github_repository", "url": url, "authorization_token": token}
            if args.branch:
                res["checkout"] = {"type": "branch", "name": args.branch}
            resources.append(res)
        session = client.beta.sessions.create(
            agent=state["agents"]["lead"],
            environment_id=state["environment_id"],
            title=args.task[:80],
            resources=resources,
            async_tools={"type": "enabled"},  # agents keep working while tool calls run
            budget={"type": "limit", "max_list_cost": {"amount": str(round(args.budget * 100)), "currency": "USD"}},
        )
        session_id = session.id
        say("system", f"Session {session_id} (budget ${args.budget:.2f})")
        say("system", f"Watch it in the Console: https://platform.claude.com/workspaces/default/agents/sessions/{session_id}")
        repos = ", ".join(args.repo)
        if args.chat:
            kickoff = [{"type": "user.message", "content": [{"type": "text", "text": f"Repos: {repos}\n\n{args.task}"}]}]
        else:
            kickoff = [{"type": "user.define_outcome", "description": f"Repos: {repos}\n\n{args.task}",
                        "rubric": {"type": "text", "content": RUBRIC}, "max_iterations": 3}]

    watcher = Watcher(session_id, args.unattended)
    send(session_id, kickoff)
    while True:
        result = watcher.follow()
        report(session_id)
        if result == "budget":
            say("system", "Paused at the budget. Raise it in the Console (or via sessions.update) to let the team continue.")
        elif result == "failed":
            say("system", "The session stopped on an error; see the Console link for details.")
        download_outputs(session_id)
        if args.unattended or result == "failed":
            break
        try:
            follow_up = input("\nFollow-up for the team (Enter to quit): ").strip()
        except EOFError:
            break
        if not follow_up:
            break
        send(session_id, [{"type": "user.message", "content": [{"type": "text", "text": follow_up}]}])
    say("system", f"Resume later with: python run.py --session {session_id} \"<follow-up>\"")


if __name__ == "__main__":
    main()
