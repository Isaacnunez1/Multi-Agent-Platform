"""The team handbook: the user's own rules, kept by QoreBit rather than by any AI company.

Rules apply everywhere or to one project. Atlas is given them every turn, and they are also
written into the instruction files each AI's app reads by itself in the project folder
(CLAUDE.md for Claude Code, AGENTS.md for Codex, GEMINI.md for Gemini when it's there), inside a
marked block QoreBit owns. So the rules hold for every employee, and even when the user works in
those apps outside QoreBit. Switching AIs loses nothing."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

START = "<!-- QoreBit team handbook: start (edit these rules in QoreBit's Handbook; this block is rewritten) -->"
END = "<!-- QoreBit team handbook: end -->"
BLOCK = re.compile(re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.S)
FILES = ("CLAUDE.md", "AGENTS.md")          # always: the user's two main AIs
OPTIONAL = ("GEMINI.md",)                     # only when the project already has one


def clean(s: str) -> str:
    return " ".join(str(s or "").split())[:400]


class Handbook:
    def __init__(self, home: Path):
        self.file = home / "handbook.json"
        self.lock = threading.Lock()
        try:
            self.rules: list[dict] = json.loads(self.file.read_text(encoding="utf-8")).get("rules", [])
        except (OSError, ValueError):
            self.rules = []

    def _save(self) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rules": self.rules}, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def for_project(self, project: str) -> list[dict]:
        """Rules that apply in this project: everywhere ones first, then the project's own."""
        return ([r for r in self.rules if not r.get("project")] +
                [r for r in self.rules if project and r.get("project") == project])

    def add(self, text: str, project: str = "") -> dict:
        text = clean(text)
        if not text:
            raise ValueError("Write the rule first.")
        with self.lock:
            if any(r["text"].lower() == text.lower() and r.get("project", "") == project for r in self.rules):
                raise ValueError("That rule is already in the handbook.")
            rule = {"id": secrets.token_hex(4), "t": time.time(), "text": text, "project": project}
            self.rules.append(rule)
            self._save()
        return rule

    def delete(self, rid: str) -> dict | None:
        with self.lock:
            gone = next((r for r in self.rules if r["id"] == rid), None)
            self.rules = [r for r in self.rules if r["id"] != rid]
            self._save()
        return gone

    def restore(self, rule: dict) -> None:
        """Undo a delete: the rule goes back exactly where it was in time."""
        if not (isinstance(rule, dict) and rule.get("id") and clean(rule.get("text"))):
            return
        with self.lock:
            if any(r["id"] == rule["id"] for r in self.rules):
                return
            self.rules.append({"id": str(rule["id"]), "t": float(rule.get("t") or time.time()),
                               "text": clean(rule["text"]), "project": str(rule.get("project") or "")})
            self.rules.sort(key=lambda r: r["t"])
            self._save()

    def reminder(self, project: str) -> str:
        rules = self.for_project(project)
        if not rules:
            return ""
        return ("\n\nTHE USER'S HANDBOOK RULES (they wrote these; follow them in all work, and make sure every brief "
                "you hand out respects them):\n" + "\n".join(f"- {r['text']}" for r in rules))

    def block(self, project: str) -> str:
        rules = self.for_project(project)
        if not rules:
            return ""
        return (f"{START}\n## Team handbook (QoreBit by Noctera)\n\n"
                "The owner of this project set these rules. Follow them in all work here.\n\n" +
                "\n".join(f"- {r['text']}" for r in rules) + f"\n{END}\n")

    def sync(self, project: str) -> list[str]:
        """Writes the rules into the project's instruction files. Returns the files it changed."""
        folder = Path(project) if project else None
        if not (folder and folder.is_dir()):
            return []
        block, changed = self.block(project), []
        for name in FILES + OPTIONAL:
            path = folder / name
            try:
                old = path.read_text(encoding="utf-8") if path.exists() else None
            except OSError:
                continue
            if old is None and (not block or name in OPTIONAL):
                continue
            body = BLOCK.sub("", old or "")
            if block:
                new = block + ("\n" + body.lstrip("\n") if body.strip() else "")
            else:
                new = body.lstrip("\n")
            if new == (old or ""):
                continue
            try:
                if not new.strip():
                    path.unlink()           # QoreBit made this file and it's empty again
                else:
                    path.write_text(new, encoding="utf-8")
                changed.append(name)
            except OSError:
                pass
        return changed
