"""Teammates that run on an AI's own command-line app, signed in with your subscription.

Each assignment starts the app once in "headless" mode inside the project folder. The app
uses its own built-in tools to read, edit and run things, then prints its report, which
goes back to the lead. No API key or credits: usage counts against your plan's limits.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import apart
from .config import Seat

WORKER_RULES = """You are {name}, one member of a software team of different AIs working in the same project folder. The lead gave you the assignment below. Teammates share the files, not your conversation.
Your job on this team: {about}{persona}
{mode}
When you finish, reply with a short report that stands on its own. Its FIRST line is "Summary: " and one or two plain sentences a non-programmer understands (what you did or found, and whether it worked). Then, briefly: files you touched (by path), what you ran and its result, anything still open. Keep it under about 15 lines: no pasted code, no long quotes, no essays; the files hold the work. Never invent results you did not see.{handoff}

ASSIGNMENT:
{task}"""

READ_ONLY = "Do NOT create, edit or delete any file, and run nothing that changes the project. Read and report only."
READ_WRITE = "Keep changes to what the assignment asks. Do not commit or push unless it says to."
HANDOFF = """
End the report with a handoff note for whoever works on this next (they will not see this conversation):
Handoff:
- Done: what is finished
- Left: what is still to do (or "nothing")
- Watch out: anything surprising or fragile you found (or "nothing")"""
ANSWER = "Answer the question below from what it tells you and what you can read in the folder. Change nothing.\n\nQUESTION:\n{question}"


def with_web(cmd: list[str]) -> list[str]:
    """Lets employees search and read the web. They run with no window, so nobody could click
    "Allow" and the search would be refused: Claude Code gets the two web tools pre-allowed,
    Codex gets its live web search turned on."""
    app = Path(cmd[0]).stem.lower() if cmd else ""
    if app == "claude" and not any(a.startswith("--allowedTools") or a.startswith("--allowed-tools") for a in cmd):
        return [cmd[0], "--allowedTools", "WebSearch,WebFetch", *cmd[1:]]
    if app == "codex" and "--search" not in cmd and len(cmd) > 1 and cmd[1] == "exec":
        return [cmd[0], "--search", *cmd[1:]]
    return cmd


def resolve(cmd: list[str], prompt_in_args: bool) -> list[str]:
    exe = shutil.which(cmd[0])
    if not exe:
        raise FileNotFoundError(f"{cmd[0]} is not installed or not on PATH")
    if os.name == "nt" and exe.lower().endswith((".cmd", ".bat")) and prompt_in_args:
        # Windows runs .cmd/.bat through cmd.exe, which would interpret characters in the
        # prompt (& | > ...) as commands. Prompts must go through standard input instead.
        raise RuntimeError(f"{cmd[0]} is a .cmd script on Windows: set stdin = true for this seat "
                           "(and remove {prompt} from its cli) so the prompt is not passed as an argument")
    return [exe, *cmd[1:]]


class CliAgent:
    """Same interface the lead uses for API teammates: run(task), answer(question), label."""

    def __init__(self, seat: Seat, workspace: Path, say):
        self.seat, self.workspace, self.say = seat, workspace, say

    @property
    def label(self) -> str:
        return f"{self.seat.name} ({self.seat.cli[0]})"

    @property
    def who(self) -> str:
        s = self.seat
        return f"{s.nickname} (the {s.name} employee)" if s.nickname else s.name

    @property
    def persona(self) -> str:
        if not self.seat.personality:
            return ""
        return (f"\nYour personality: {self.seat.personality}\nWrite your report in the first person, in that voice: "
                "warm, human and brief. Personality never comes before accuracy.")

    def run(self, task: str) -> str:
        mode = READ_ONLY if self.seat.read_only else READ_WRITE
        return self.call(WORKER_RULES.format(name=self.who, about=self.seat.about, persona=self.persona, mode=mode, task=task,
                                             handoff=HANDOFF))

    def answer(self, question: str) -> str:
        return self.call(WORKER_RULES.format(name=self.who, about=self.seat.about, persona=self.persona, mode=READ_ONLY,
                                             task=ANSWER.format(question=question), handoff=""))

    def call(self, prompt: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "last_message.txt"
            args = [a.replace("{prompt}", prompt).replace("{output_file}", str(out_file)) for a in self.seat.cli]
            args = resolve(apart.claude(with_web(args)), prompt_in_args="{prompt}" in self.seat.cli)
            try:
                done = subprocess.run(args, cwd=self.workspace, input=prompt if self.seat.stdin else None,
                                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      timeout=self.seat.timeout)
            except subprocess.TimeoutExpired:
                return f"{self.seat.name} did not finish within {self.seat.timeout} seconds and was stopped."
            # Some apps (e.g. Codex with -o) write their final message to a file; prefer it.
            text = out_file.read_text(encoding="utf-8", errors="replace").strip() if out_file.exists() else done.stdout.strip()
            if done.returncode != 0:
                detail = (done.stderr or done.stdout).strip()[-3000:]
                hint, low = "", detail.lower()
                if any(w in low for w in ("usage limit", "rate limit", "quota", "429", "limit reached", "too many requests")):
                    hint = (f"\n(Hint: {self.seat.plan or 'this plan'} looks out of usage for now. "
                            "Give the work to a teammate on another plan.)")
                elif any(w in low for w in ("login", "log in", "sign in", "auth", "unauthorized", "401")):
                    hint = f"\n(Hint: run `{self.seat.cli[0]}` once in a terminal and sign in.)"
                return f"{self.seat.name}'s app exited with code {done.returncode}.\n{text}\n{detail}{hint}".strip()
            return text or "(no output)"
