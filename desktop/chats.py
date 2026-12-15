"""Each project keeps its own chat. Switching projects puts the current chat away and brings
back the one that project had (what was said, and the manager's memory of it)."""

import json
import re
import threading
import time
from pathlib import Path

KEEP = ("you", "manager")   # what's shown again when you come back to a project
GITHUB = re.compile(r"url\s*=\s*(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", re.M)


def repo_of(folder: str) -> str:
    """owner/name of the GitHub project a folder is saved to, or ""."""
    try:
        m = GITHUB.search((Path(folder) / ".git" / "config").read_text(encoding="utf-8", errors="replace"))
        return m.group(1) if m else ""
    except OSError:
        return ""


class Chats:
    def __init__(self, file: Path):
        self.file = file
        self.lock = threading.Lock()
        try:
            self.data: dict = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        except (OSError, ValueError):
            self.data = {}

    def _save(self) -> None:
        try:
            self.file.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass

    def stash(self, project: str, manager) -> None:
        if not project:
            return
        said = [{"type": e["type"], "text": e.get("text", ""), "t": e["t"]}
                for e in manager.feed.since(manager.chat_start) if e["type"] in KEEP]
        with self.lock:
            if said or manager.session_id:
                self.data[project] = {"session_id": manager.session_id, "messages": said[-300:], "t": time.time()}
            else:
                self.data.pop(project, None)
            self._save()

    def restore(self, project: str, manager) -> None:
        chat = self.data.get(project)
        if not chat:
            return
        manager.session_id = chat.get("session_id")
        for m in chat.get("messages", []):
            manager.feed.add(m["type"], text=m.get("text", ""), restored=True)

    def forget(self, project: str) -> None:
        with self.lock:
            if self.data.pop(project, None) is not None:
                self._save()

    def last_used(self, project: str) -> float:
        return float(self.data.get(project, {}).get("t", 0))
