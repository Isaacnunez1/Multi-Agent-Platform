"""Every chat you've had, kept: like Claude's Recents. Each project remembers which chat was open,
and any chat can be opened again (what was said, and the manager's memory of it)."""

import json
import re
import secrets
import threading
import time
from pathlib import Path

KEEP = ("you", "manager")   # what's shown again when you come back to a chat
GITHUB = re.compile(r"url\s*=\s*(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", re.M)
MAX_CHATS = 300


def repo_of(folder: str) -> str:
    """owner/name of the GitHub project a folder is saved to, or ""."""
    try:
        m = GITHUB.search((Path(folder) / ".git" / "config").read_text(encoding="utf-8", errors="replace"))
        return m.group(1) if m else ""
    except OSError:
        return ""


def title_of(messages: list[dict]) -> str:
    first = next((m.get("text", "") for m in messages if m.get("type") == "you"), "")
    words = " ".join(first.split())
    words = re.sub(r"^\(.*?\)\s*", "", words)          # "(Scheduled job, …) Check…" -> "Check…"
    words = re.sub(r"\[Attached picture:[^\]]*\]", "", words).strip()
    return (words[:60] + ("…" if len(words) > 60 else "")) or "New chat"


class Chats:
    def __init__(self, file: Path):
        self.file = file
        self.lock = threading.Lock()
        try:
            data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        except (OSError, ValueError):
            data = {}
        if data.get("version") != 2:           # 0.1.15 and older: one chat per project
            old, data = data, {"version": 2, "chats": {}, "current": {}}
            for project, chat in old.items():
                if isinstance(chat, dict) and chat.get("messages"):
                    cid = secrets.token_hex(5)
                    data["chats"][cid] = {"id": cid, "project": project, "session_id": chat.get("session_id"),
                                          "messages": chat["messages"], "t": chat.get("t", time.time()),
                                          "title": title_of(chat["messages"])}
                    data["current"][project] = cid
        data.setdefault("folders", [])   # Pinned: [{id, name}], in order
        self.data = data

    @property
    def chats(self) -> dict:
        return self.data["chats"]

    def _save(self) -> None:
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            tmp.replace(self.file)
        except OSError:
            pass

    def current(self, project: str) -> str | None:
        cid = self.data["current"].get(project)
        return cid if cid in self.chats else None

    def stash(self, project: str, manager) -> None:
        """Saves the chat that's open in this project."""
        if not project:
            return
        said = [{"type": e["type"], "text": e.get("text", ""), "t": e["t"]}
                for e in manager.feed.since(manager.chat_start) if e["type"] in KEEP and not e.get("meeting")]
        if not (said or manager.session_id):
            return
        with self.lock:
            cid = self.current(project)
            if not cid:
                cid = secrets.token_hex(5)
                self.chats[cid] = {"id": cid, "project": project, "title": "", "created": time.time()}
                self.data["current"][project] = cid
            chat = self.chats[cid]
            chat.update(session_id=manager.session_id, messages=said[-300:], t=time.time())
            if not chat.get("renamed"):
                chat["title"] = title_of(said)
            if len(self.chats) > MAX_CHATS:     # forget the oldest
                loose = [c for c in self.chats.values() if c.get("pin") is None]   # pinned chats are kept
                for old in sorted(loose, key=lambda c: c.get("t", 0))[:max(0, len(self.chats) - MAX_CHATS)]:
                    self.chats.pop(old["id"], None)
            self._save()

    def restore(self, project: str, manager, chat_id: str | None = None) -> None:
        """Opens a chat (by default the one this project had open) into the manager."""
        with self.lock:
            if chat_id is not None:
                self.data["current"][project] = chat_id
                self._save()
        chat = self.chats.get(self.current(project) or "")
        if not chat:
            return
        manager.session_id = chat.get("session_id")
        for m in chat.get("messages", []):
            manager.feed.add(m["type"], text=m.get("text", ""), restored=True)

    def start_new(self, project: str) -> None:
        with self.lock:
            self.data["current"].pop(project, None)
            self._save()

    def delete(self, chat_id: str) -> dict | None:
        with self.lock:
            chat = self.chats.pop(chat_id, None)
            for p, cid in list(self.data["current"].items()):
                if cid == chat_id:
                    self.data["current"].pop(p)
            self._save()
        return chat

    def rename(self, chat_id: str, title: str) -> None:
        title = " ".join(str(title).split())[:80]
        with self.lock:
            if chat_id in self.chats and title:
                self.chats[chat_id].update(title=title, renamed=True)
                self._save()

    def listing(self) -> list[dict]:
        """Every chat, newest first, for the Recents list."""
        out = [{"id": c["id"], "project": c["project"], "project_name": Path(c["project"]).name or c["project"],
                "title": c.get("title") or "New chat", "t": c.get("t", 0),
                "pin": c.get("pin"), "pin_order": c.get("pin_order", 0),
                "count": sum(1 for m in c.get("messages", []) if m.get("type") == "you")}
               for c in self.chats.values()]
        return sorted(out, key=lambda c: -c["t"])

    # -- Pinned: chats you keep at hand, in folders you name ---------------------------------
    @property
    def folders(self) -> list[dict]:
        return self.data["folders"]

    def pin(self, chat_id: str, folder: str | None, before: str | None = None) -> None:
        """Pins a chat into a folder ("" = Pinned itself, None = unpin), placed before another chat."""
        with self.lock:
            chat = self.chats.get(chat_id)
            if not chat:
                raise ValueError("That chat doesn't exist any more.")
            if folder and folder not in {f["id"] for f in self.folders}:
                raise ValueError("That folder doesn't exist any more.")
            if folder is None:
                chat.pop("pin", None), chat.pop("pin_order", None)
            else:
                chat["pin"] = folder
                mates = sorted((c for c in self.chats.values() if c.get("pin") == folder and c["id"] != chat_id),
                               key=lambda c: c.get("pin_order", 0))
                at = next((i for i, c in enumerate(mates) if c["id"] == before), len(mates))
                mates.insert(at, chat)
                for i, c in enumerate(mates):
                    c["pin_order"] = i
            self._save()

    def new_folder(self, name: str) -> dict:
        name = " ".join(str(name).split())[:40] or "New folder"
        with self.lock:
            f = {"id": secrets.token_hex(4), "name": name}
            self.folders.append(f)
            self._save()
        return f

    def rename_folder(self, folder_id: str, name: str) -> None:
        name = " ".join(str(name).split())[:40]
        with self.lock:
            for f in self.folders:
                if f["id"] == folder_id and name:
                    f["name"] = name
            self._save()

    def move_folder(self, folder_id: str, before: str | None) -> None:
        with self.lock:
            f = next((f for f in self.folders if f["id"] == folder_id), None)
            if not f:
                return
            self.folders.remove(f)
            at = next((i for i, x in enumerate(self.folders) if x["id"] == before), len(self.folders))
            self.folders.insert(at, f)
            self._save()

    def delete_folder(self, folder_id: str) -> None:
        """The folder goes; its chats stay pinned, at the top level."""
        with self.lock:
            self.data["folders"] = [f for f in self.folders if f["id"] != folder_id]
            for c in self.chats.values():
                if c.get("pin") == folder_id:
                    c["pin"] = ""
            self._save()

    def has_chat(self, project: str) -> bool:
        return any(c["project"] == project for c in self.chats.values())

    def forget(self, project: str) -> None:   # kept for older callers: now just starts a new chat
        self.start_new(project)

    def last_used(self, project: str) -> float:
        return max([c.get("t", 0) for c in self.chats.values() if c["project"] == project] or [0])
