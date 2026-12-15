"""A stand-in for an AI command-line app, used by the tests.

Reads the prompt from an argument after -p, or from standard input when given "-" or no
prompt. Writes a note into the current folder (like an app editing the project) and prints
or writes (-o FILE) a short report.
"""
import sys
from pathlib import Path

args = sys.argv[1:]
out = None
if "-o" in args:
    out = args[args.index("-o") + 1]
prompt = args[args.index("-p") + 1] if "-p" in args and args.index("-p") + 1 < len(args) else sys.stdin.read()
if "FAIL-PLEASE" in prompt:
    print("error: not signed in, please log in", file=sys.stderr)
    sys.exit(3)
task = prompt.split("ASSIGNMENT:", 1)[-1].strip().splitlines()[0]
if "slowly" in task:
    import time
    time.sleep(6)
name = prompt.split("You are ", 1)[1].split(",", 1)[0]
if "Do NOT create" not in prompt:
    Path(f"note-{name}.txt").write_text(task + "\n")
report = f"{name} did: {task}"
if out:
    Path(out).write_text(report)
    print("progress noise that should be ignored")
else:
    print(report)
