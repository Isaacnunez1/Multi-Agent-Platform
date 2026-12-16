"""The tools every agent shares, whatever AI it runs on.

All paths are relative to the workspace folder and cannot leave it. Tool definitions are
written once as JSON Schema here; each model adapter converts them to its provider's format.
"""

import os
import re
import subprocess
import threading
from pathlib import Path

MAX_OUTPUT = 20_000  # characters of tool output handed back to a model
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "bin", "obj", "dist", "build", ".team"}


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


STR = {"type": "string"}
INT = {"type": "integer"}

WORKSPACE_TOOLS: dict[str, dict] = {
    "list_files": {
        "description": "List files under a folder of the workspace (recursively, skipping .git, build and dependency folders).",
        "schema": _schema({"path": {**STR, "description": "Folder, relative to the workspace. Use . for the root."}}, ["path"]),
    },
    "read_file": {
        "description": "Read a text file with line numbers. For big files, read a range of lines.",
        "schema": _schema({
            "path": STR,
            "start_line": {**INT, "description": "First line, from 1. Use 1 for the start."},
            "end_line": {**INT, "description": "Last line. Use 0 for the end of the file."},
        }, ["path", "start_line", "end_line"]),
    },
    "write_file": {
        "description": "Create a file or replace its whole content. Prefer edit_file for changes to an existing file.",
        "schema": _schema({"path": STR, "content": STR}, ["path", "content"]),
    },
    "edit_file": {
        "description": "Replace one exact passage in a file. old_text must appear exactly once; include surrounding lines to make it unique.",
        "schema": _schema({"path": STR, "old_text": STR, "new_text": STR}, ["path", "old_text", "new_text"]),
    },
    "search": {
        "description": "Search file contents with a regular expression. Returns path:line: text for each match.",
        "schema": _schema({"pattern": STR, "path": {**STR, "description": "Folder to search. Use . for all."}}, ["pattern", "path"]),
    },
    "run_command": {
        "description": "Run a shell command in the workspace root (build, test, git...). Returns exit code and output. The user may have to approve it.",
        "schema": _schema({
            "command": STR,
            "timeout_seconds": {**INT, "description": "Kill the command after this many seconds. 300 is a good default."},
        }, ["command", "timeout_seconds"]),
    },
}


def validate(schema: dict, args: object) -> str | None:
    """Returns a problem description, or None when args match the (flat) schema."""
    if not isinstance(args, dict):
        return "arguments must be a JSON object"
    props = schema["properties"]
    for key in schema["required"]:
        if key not in args:
            return f"missing required argument {key!r}"
    for key, value in args.items():
        if key not in props:
            return f"unknown argument {key!r}"
        t = props[key].get("type")
        ok = {"string": isinstance(value, str),
              "integer": isinstance(value, int) and not isinstance(value, bool),
              "array": isinstance(value, list)}.get(t, True)
        if not ok:
            return f"argument {key!r} must be a {t}"
    return None


def clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    half = MAX_OUTPUT // 2
    return text[:half] + f"\n... [{len(text) - MAX_OUTPUT} characters cut] ...\n" + text[-half:]


class Workspace:
    def __init__(self, root: Path, commands: str, approve):
        self.root = root.resolve()
        self.commands = commands      # "ask" or "auto"
        self.approve = approve        # approve(agent_name, command) -> bool
        self.write_lock = threading.Lock()

    def path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise ValueError(f"{rel} is outside the workspace")
        return p

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def walk(self, base: Path):
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for f in sorted(filenames):
                yield Path(dirpath) / f

    # -- tools ----------------------------------------------------------------------
    def list_files(self, path: str) -> str:
        files = [self.rel(f) for f in self.walk(self.path(path))]
        more = f"\n... and {len(files) - 1000} more" if len(files) > 1000 else ""
        return "\n".join(files[:1000]) + more if files else "(no files)"

    def read_file(self, path: str, start_line: int, end_line: int) -> str:
        lines = self.path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(start_line, 1)
        end = len(lines) if end_line <= 0 else min(end_line, len(lines))
        body = "\n".join(f"{n}\t{lines[n - 1]}" for n in range(start, end + 1))
        return clip(body or "(empty)") + f"\n[{len(lines)} lines in file]"

    def write_file(self, path: str, content: str) -> str:
        p = self.path(path)
        with self.write_lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        return f"Wrote {path} ({len(content.splitlines())} lines)"

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        p = self.path(path)
        with self.write_lock:
            text = p.read_text(encoding="utf-8")
            count = text.count(old_text)
            if count != 1:
                raise ValueError(f"old_text appears {count} times in {path}; it must appear exactly once")
            p.write_text(text.replace(old_text, new_text, 1))
        return f"Edited {path}"

    def search(self, pattern: str, path: str) -> str:
        regex = re.compile(pattern)
        hits = []
        for f in self.walk(self.path(path)):
            try:
                for n, line in enumerate(f.read_text(encoding="utf-8", errors="strict").splitlines(), 1):
                    if regex.search(line):
                        hits.append(f"{self.rel(f)}:{n}: {line.strip()[:300]}")
                        if len(hits) >= 300:
                            return "\n".join(hits) + "\n... (stopped at 300 matches)"
            except (UnicodeDecodeError, OSError):
                continue
        return "\n".join(hits) or "(no matches)"

    def run_command(self, command: str, timeout_seconds: int, agent: str = "") -> str:
        if self.commands == "ask" and not self.approve(agent, command):
            return "The user declined to run this command."
        try:
            done = subprocess.run(command, shell=True, cwd=self.root, capture_output=True,
                                  text=True, errors="replace", timeout=max(1, min(timeout_seconds, 3600)))
        except subprocess.TimeoutExpired as e:
            return clip(f"Timed out after {timeout_seconds}s.\n{e.stdout or ''}{e.stderr or ''}")
        return clip(f"exit code {done.returncode}\n{done.stdout}{done.stderr}")

    def call(self, agent: str, allowed: list[str], name: str, args: object) -> tuple[str, bool]:
        """Runs a workspace tool. Returns (output, is_error)."""
        if name not in allowed:
            return f"{name} is not one of your tools.", True
        problem = validate(WORKSPACE_TOOLS[name]["schema"], args)
        if problem:
            return f"Invalid arguments for {name}: {problem}. Nothing was run.", True
        try:
            if name == "run_command":
                return self.run_command(agent=agent, **args), False
            return getattr(self, name)(**args), False
        except Exception as e:  # report every tool failure to the model so it can recover
            return f"{name} failed: {e}", True
