"""Check it before the user sees it.

A teammate who did NOT do the work checks it against a "done means…" list, in a fresh session.
The checker only proposes commands; QoreBit runs them itself and records exactly what they
printed. That recording is the proof: a line can only pass when a real, non-trivial command ran
and its output was shown to the checker. Everything else is "fail" or "couldn't check"."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

MAX_LINES = 8
TIMEOUT = 180

PLAN = """You are {who}, the team's checker. You did NOT do this work and have not seen how it was done:
check it with fresh eyes. Change nothing: read files, but do not edit, create or delete any.

What the user asked for: {task}
What the team says it did: {summary}

DONE MEANS (every line gets checked):
{lines}

For each line, choose ONE command that will be run in the project folder ({shell}) to prove it.
Good checks: run the tests, build it, run the program, search a file for what must be there.
The command must be able to FAIL if the line isn't true; "echo ok" proves nothing. It must not
change anything (no installing, deleting, committing or pushing). Read the files first so your
commands are right. If a line can't be proved by a command (how something looks, an email
arriving), give no command and say why.

Reply with ONLY a JSON list, one entry per line, in order, like:
[{{"line": 1, "command": "npm test", "expect": "all tests pass"}},
 {{"line": 2, "command": null, "why": "only a person can judge how it looks"}}]"""

JUDGE = """You are {who}, the team's checker (you did not do this work).

What the user asked for: {task}

DONE MEANS:
{lines}

QoreBit ran your checks itself. This is exactly what each one printed:
{runs}

Judge each line ONLY from the output shown: "pass" (the output proves it), "fail" (the output
shows it isn't true or the check broke) or "couldn't check" (no command, or the output doesn't
settle it). Keep each note short and plain: what the proof shows.
Reply with ONLY a JSON list like:
[{{"line": 1, "result": "pass", "note": "all 12 tests passed"}}]"""

# Commands a checker may never run: they change or publish things.
BLOCKED = re.compile(
    r"(\brm\s|\brmdir\b|\bdel\s|\berase\b|\bformat\b|\bmkfs|\bshutdown\b|\breboot\b|"
    r"\bgit\s+(push|commit|reset|checkout|clean|rebase|merge|stash|rm|restore|switch|tag)\b|"
    r"\b(npm|pnpm|yarn)\s+(publish|install|i|add|remove|uninstall)\b|\bpip\s+(install|uninstall)\b|"
    r"\bwinget\b|\bchoco\b|\bapt(-get)?\b|\bsudo\b|\bcurl\b|\bwget\b|invoke-webrequest|\biwr\b|"
    r"remove-item|\bmove-item\b|\bmv\s|\bmove\s|set-content|out-file|\bgh\s|>\s*[^&|]|\breg\s+(add|delete)\b)",
    re.I)
TRIVIAL = re.compile(r"^\s*(echo|write-host|write-output|true|exit|:|rem|cd|pwd|ver|cls)\b[^|&;]*$", re.I)


def shell_name() -> str:
    return "Windows command prompt (cmd.exe)" if os.name == "nt" else "bash"


def parse_list(text: str) -> list[dict]:
    """The first JSON list in an AI's reply ([] when there isn't one)."""
    text = re.sub(r"```(?:json)?", "", text or "")
    start = text.find("[")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            depth += {"[": 1, "]": -1}.get(text[i], 0)
            if depth == 0:
                try:
                    got = json.loads(text[start:i + 1])
                    return [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []
                except ValueError:
                    break
        start = text.find("[", start + 1)
    return []


def run_command(command: str, cwd: Path, timeout: int = TIMEOUT) -> dict:
    """QoreBit runs a check itself and keeps what it printed: this is the proof."""
    rec = {"command": command, "exit": None, "output": "", "seconds": 0}
    if BLOCKED.search(command):
        rec["output"] = "Not run: this command could change or publish something, and checks may only look."
        rec["blocked"] = True
        return rec
    started = time.time()
    flags = 0x08000000 if os.name == "nt" else 0       # CREATE_NO_WINDOW: no console pops up
    try:
        done = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=flags, stdin=subprocess.DEVNULL)
        out = (done.stdout or "") + (("\n" + done.stderr) if done.stderr else "")
        rec["exit"] = done.returncode
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        out += f"\n(Stopped after {timeout} seconds.)"
        rec["timeout"] = True
    rec["output"] = out.strip()[-3000:]
    rec["seconds"] = round(time.time() - started, 1)
    return rec


def check(call, who: str, workspace: Path, task: str, summary: str, done_means: list[str]) -> dict:
    """call(prompt) -> reply runs the checker AI in a fresh session. Returns the card's data."""
    lines = [" ".join(str(l).split()) for l in done_means if str(l).strip()][:MAX_LINES]
    if not lines:
        raise ValueError("Write the 'done means…' list first: a few short lines that must be true.")
    numbered = "\n".join(f"{i}. {l}" for i, l in enumerate(lines, 1))
    plan = parse_list(call(PLAN.format(who=who, task=task, summary=summary or "(no summary)", lines=numbered,
                                       shell=shell_name())))
    by_line = {int(p.get("line", i + 1)): p for i, p in enumerate(plan) if str(p.get("line", i + 1)).isdigit()}
    runs: dict[int, dict] = {}
    for n in range(1, len(lines) + 1):
        cmd = str((by_line.get(n) or {}).get("command") or "").strip()
        if cmd and not TRIVIAL.match(cmd):
            runs[n] = run_command(cmd, workspace)
    verdicts: dict[int, dict] = {}
    if runs:
        shown = "\n\n".join(f"Line {n}: `{r['command']}` -> exit code {r['exit'] if r['exit'] is not None else 'none'}"
                            f"\n{r['output'] or '(printed nothing)'}" for n, r in runs.items())
        for v in parse_list(call(JUDGE.format(who=who, task=task, lines=numbered, runs=shown))):
            if str(v.get("line", "")).isdigit():
                verdicts[int(v["line"])] = v
    out = []
    for n, text in enumerate(lines, 1):
        p, r, v = by_line.get(n) or {}, runs.get(n), verdicts.get(n) or {}
        result = str(v.get("result", "")).lower().replace("’", "'")
        result = "pass" if result == "pass" else "fail" if result == "fail" else "couldn't check"
        note = str(v.get("note") or "").strip()
        if not r:                       # nothing ran: there's no proof, whatever anyone says
            result = "couldn't check"
            cmd = str(p.get("command") or "").strip()
            note = ("Only an echo-style command was offered, which proves nothing." if cmd else
                    str(p.get("why") or "No command could check this.")).strip()
        elif r.get("blocked") or r.get("timeout") or r["exit"] is None:
            result = "couldn't check"
            note = note or r["output"].splitlines()[-1]
        out.append({"line": text, "result": result, "note": note[:300],
                    "proof": r and {k: r[k] for k in ("command", "exit", "output", "seconds")}})
    counts = {k: sum(1 for x in out if x["result"] == k) for k in ("pass", "fail", "couldn't check")}
    return {"lines": out, "counts": counts}


def report(card: dict, checker: str) -> str:
    """The plain-text version the manager reads."""
    mark = {"pass": "PASS", "fail": "FAIL", "couldn't check": "COULDN'T CHECK"}
    rows = [f"- {mark[x['result']]}: {x['line']}" + (f" ({x['note']})" if x["note"] else "") +
            (f"\n  proof: `{x['proof']['command']}` exit {x['proof']['exit']}" if x["proof"] else "") for x in card["lines"]]
    c = card["counts"]
    unsure = c["couldn't check"]
    return (f"Checked by {checker} in a fresh session; QoreBit ran the commands itself.\n"
            f"{c['pass']} pass, {c['fail']} fail, {unsure} couldn't check.\n" + "\n".join(rows))
