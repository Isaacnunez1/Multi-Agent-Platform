"""The team's decision history: the big choices made in each project, and why.

Decisions come from meetings (their resolution), from Atlas (a "Decision:" line when a big
choice was made in the chat) and from the user (added by hand). Atlas is reminded of them
every turn, so the team keeps to them until the user changes their mind."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

LINE = re.compile(r"^[\s>*_#-]*decision\**\s*:\**\s*(.+?)\s*$", re.I | re.M)
WHY = re.compile(r"^[\s>*_#-]*why\**\s*:\**\s*(.+?)\s*$", re.I | re.M)


def clean(s: str) -> str:
    return " ".join(str(s or "").replace("**", "").replace("`", "").split())


def from_text(text: str) -> list[tuple[str, str]]:
    """("Decision: use SQLite — Why: one file, no server") or a Decision: line with a Why: line under it."""
    out = []
    for m in LINE.finditer(text or ""):
        line = clean(m.group(1))
        parts = re.split(r"\s*[—–-]*\s*\(?\bwhy\s*:\s*", line, maxsplit=1, flags=re.I)
        what, why = parts[0], (parts[1] if len(parts) > 1 else "")
        if not why:
            nxt = WHY.search(text, m.end())
            if nxt and nxt.start() - m.end() < 3:
                why = clean(nxt.group(1))
        what = what.rstrip(" .—–-")
        if len(what) > 3:
            out.append((what[:300], why.rstrip(")")[:300]))
    return out


GONE = "_deleted"


class Decisions:
    def __init__(self, home: Path):
        self.file = home / "decisions.json"
        self.lock = threading.Lock()
        try:
            self.data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.gone: dict = self.data.pop(GONE, {})   # deleted decisions: id -> when (so sync doesn't bring them back)

    def _save(self) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({**self.data, GONE: self.gone}, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def listing(self, project: str) -> list[dict]:
        return sorted(self.data.get(project, []), key=lambda d: -d["t"])

    def add(self, project: str, decision: str, why: str = "", source: str = "you", ref: str = "") -> dict | None:
        decision, why = clean(decision)[:300], clean(why)[:300]
        if not (project and decision):
            return None
        with self.lock:
            items = self.data.setdefault(project, [])
            if any(d["decision"].lower() == decision.lower() or (ref and d.get("ref") == ref) for d in items):
                return None
            d = {"id": secrets.token_hex(4), "t": time.time(), "decision": decision, "why": why, "source": source, "ref": ref}
            items.append(d)
            del items[:-200]
            self._save()
            return d

    def delete(self, project: str, did: str) -> None:
        with self.lock:
            self.data[project] = [d for d in self.data.get(project, []) if d["id"] != did]
            self.gone[did] = time.time()
            self._save()

    def reminder(self, project: str) -> str:
        items = self.listing(project)[:12]
        if not items:
            return ""
        lines = "\n".join(f"- {d['decision']}" + (f" (why: {d['why']})" if d.get("why") else "") for d in items)
        return ("\n\nDECISIONS ALREADY MADE IN THIS PROJECT (newest first). Keep to them. If a request goes against one, "
                "say so and ask before changing course:\n" + lines)

    # -- sync ------------------------------------------------------------------------------
    def export(self, key) -> dict:
        with self.lock:
            out: dict = {}
            for project, items in self.data.items():
                out.setdefault(key(project), []).extend(items)
            return {"projects": out, "gone": self.gone}

    def merge(self, theirs: dict, path) -> None:
        if not isinstance(theirs, dict):
            return
        with self.lock:
            for did, t in (theirs.get("gone") or {}).items():
                self.gone[did] = max(float(t or 0), float(self.gone.get(did) or 0))
            known = {d["id"] for items in self.data.values() for d in items}
            for k, items in (theirs.get("projects") or {}).items():
                for d in items if isinstance(items, list) else []:
                    if isinstance(d, dict) and d.get("id") and d["id"] not in known and d["id"] not in self.gone:
                        self.data.setdefault(path(k), []).append(d)
                        known.add(d["id"])
            for project in list(self.data):
                self.data[project] = sorted((d for d in self.data[project] if d["id"] not in self.gone),
                                            key=lambda d: d.get("t", 0))[-200:]
            self._save()
