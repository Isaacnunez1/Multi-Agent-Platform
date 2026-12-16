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
        data.setdefault("gone", {})      # deleted chats and folders: id -> when (so sync doesn't bring them back)
        data.setdefault("folders_u", 0)  # when Pinned's folders last changed
        self.data = data
        self.machine = ""                # this computer's id: Atlas's memory of a chat lives on one computer
        self.recap_for = None            # set by restore(): a chat from another computer, to recap for Atlas

    @staticmethod
    def _touch(chat: dict) -> None:
        chat["u"] = time.time()

    def _folders_changed(self) -> None:
        self.data["folders_u"] = time.time()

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
            said = said[-300:]
            if chat.get("messages") == said and chat.get("session_id") == manager.session_id and chat.get("u"):
                return                                  # nothing new: keep its time, so a newer copy elsewhere wins
            chat.update(session_id=manager.session_id, messages=said, t=time.time(),
                        machine=self.machine if manager.session_id else chat.get("machine", ""))
            self._touch(chat)
            if not chat.get("renamed"):
                chat["title"] = title_of(said)
            if len(self.chats) > MAX_CHATS:     # forget the oldest
                loose = [c for c in self.chats.values() if c.get("pin") is None]   # pinned chats are kept
                for old in sorted(loose, key=lambda c: c.get("t", 0))[:max(0, len(self.chats) - MAX_CHATS)]:
                    self.chats.pop(old["id"], None)
                    self.data["gone"][old["id"]] = time.time()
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
        here = not chat.get("machine") or not self.machine or chat.get("machine") == self.machine
        manager.session_id = chat.get("session_id") if here else None
        manager.recap = "" if here else recap(chat.get("messages", []))
        for m in chat.get("messages", []):
            manager.feed.add(m["type"], text=m.get("text", ""), restored=True)

    def start_new(self, project: str) -> None:
        with self.lock:
            self.data["current"].pop(project, None)
            self._save()

    def delete(self, chat_id: str) -> dict | None:
        with self.lock:
            chat = self.chats.pop(chat_id, None)
            if chat:
                self.data["gone"][chat_id] = time.time()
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
                self._touch(self.chats[chat_id])
                self._save()

    def listing(self) -> list[dict]:
        """Every chat, newest first, for the Recents list."""
        here: dict[str, bool] = {}
        for c in self.chats.values():
            if c["project"] not in here:
                here[c["project"]] = Path(c["project"]).is_dir()
        out = [{"id": c["id"], "project": c["project"], "project_name": Path(c["project"]).name or c["project"],
                "away": not here[c["project"]],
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
                    self._touch(c)
            if folder is None:
                self._touch(chat)
            self._save()

    def new_folder(self, name: str) -> dict:
        name = " ".join(str(name).split())[:40] or "New folder"
        with self.lock:
            f = {"id": secrets.token_hex(4), "name": name}
            self.folders.append(f)
            self._folders_changed()
            self._save()
        return f

    def rename_folder(self, folder_id: str, name: str) -> None:
        name = " ".join(str(name).split())[:40]
        with self.lock:
            for f in self.folders:
                if f["id"] == folder_id and name:
                    f["name"] = name
            self._folders_changed()
            self._save()

    def move_folder(self, folder_id: str, before: str | None) -> None:
        with self.lock:
            f = next((f for f in self.folders if f["id"] == folder_id), None)
            if not f:
                return
            self.folders.remove(f)
            at = next((i for i, x in enumerate(self.folders) if x["id"] == before), len(self.folders))
            self.folders.insert(at, f)
            self._folders_changed()
            self._save()

    def delete_folder(self, folder_id: str) -> None:
        """The folder goes; its chats stay pinned, at the top level."""
        with self.lock:
            self.data["folders"] = [f for f in self.folders if f["id"] != folder_id]
            for c in self.chats.values():
                if c.get("pin") == folder_id:
                    c["pin"] = ""
                    self._touch(c)
            self._folders_changed()
            self._save()

    def has_chat(self, project: str) -> bool:
        return any(c["project"] == project for c in self.chats.values())

    def forget(self, project: str) -> None:   # kept for older callers: now just starts a new chat
        self.start_new(project)

    def last_used(self, project: str) -> float:
        return max([c.get("t", 0) for c in self.chats.values() if c["project"] == project] or [0])

    # -- sync: the same chats on every computer ------------------------------------------------
    def export(self, key) -> dict:
        """Every chat with its project as a name all computers understand (see sync.Places)."""
        with self.lock:
            chats = {}
            for cid, c in self.chats.items():
                c = dict(c)
                c["project"] = c.get("key") if c.get("key") and not Path(c["project"]).is_dir() else key(c["project"])
                c.pop("key", None)
                c.setdefault("u", c.get("t", 0))
                chats[cid] = c
            return {"chats": chats, "folders": self.folders, "folders_u": self.data.get("folders_u", 0),
                    "gone": self.data["gone"]}

    def merge(self, theirs: dict, path, machine: str = "") -> set[str]:
        """Takes in another computer's chats: the newer copy of each chat wins, deletions stick.
        Returns the ids of chats that changed here."""
        if not isinstance(theirs, dict):
            return set()
        changed: set[str] = set()
        with self.lock:
            gone = self.data["gone"]
            for cid, t in (theirs.get("gone") or {}).items():
                gone[cid] = max(float(t or 0), float(gone.get(cid) or 0))
            for cid, c in (theirs.get("chats") or {}).items():
                if not (isinstance(c, dict) and isinstance(c.get("messages", []), list)):
                    continue
                u = float(c.get("u") or c.get("t") or 0)
                if float(gone.get(cid) or 0) >= u:
                    continue
                mine = self.chats.get(cid)
                if mine and float(mine.get("u") or mine.get("t") or 0) >= u:
                    continue
                c = dict(c, id=cid, u=u, key=c.get("project", ""))
                c["project"] = path(c["key"])
                self.chats[cid] = c
                changed.add(cid)
            for cid, t in gone.items():
                c = self.chats.get(cid)
                if c and float(c.get("u") or c.get("t") or 0) <= float(t):
                    self.chats.pop(cid)
                    changed.add(cid)
            if float(theirs.get("folders_u") or 0) > float(self.data.get("folders_u") or 0) \
                    and isinstance(theirs.get("folders"), list):
                self.data["folders"] = [{"id": str(f["id"]), "name": str(f.get("name", ""))[:40]}
                                        for f in theirs["folders"] if isinstance(f, dict) and f.get("id")]
                self.data["folders_u"] = float(theirs["folders_u"])
            for p, cid in list(self.data["current"].items()):
                if cid not in self.chats:
                    self.data["current"].pop(p)
            if changed or theirs.get("folders_u"):
                self._save()
        return changed

    def relink(self, key: str, folder: str) -> None:
        """A project from another computer is here now (downloaded from GitHub): its chats follow."""
        with self.lock:
            for c in self.chats.values():
                if c.get("key") == key:
                    c["project"] = folder
            self._save()


def recap(messages: list[dict]) -> str:
    """What was said in a chat, for Atlas when it's continued on another computer."""
    lines = []
    for m in messages[-40:]:
        who = "Me" if m.get("type") == "you" else "You (Atlas)"
        text = " ".join(str(m.get("text", "")).split())
        lines.append(f"{who}: {text[:1500]}")
    body = "\n".join(lines)[-12000:]
    if not body:
        return ""
    return ("(We're continuing a conversation we had on my other computer. Here's what was said there, so you "
            "remember it. Carry on from it; don't repeat it back to me.)\n" + body + "\n(End of the earlier "
            "conversation. My new message follows.)\n\n")
