"""Noctera (or any other app of yours) can hand QoreBit work through a folder.

Drop a file in the inbox folder and QoreBit's team picks it up when it's free:
  - a .txt file: the request, in plain words (runs in the project that's open), or
  - a .json file: {"text": "the request", "project": "C:\\path\\to\\project", "from": "Noctera"}
When the team is done, the answer is written to the outbox folder as <same name>.json:
  {"id", "from", "text", "ok", "answer", "files_changed", "project", "finished"}
"""

import json
import time
from pathlib import Path

MAX_BYTES = 64 * 1024


class Inbox:
    def __init__(self, home: Path):
        self.inbox, self.outbox = home / "inbox", home / "outbox"
        self.taken = self.inbox / "taken"
        for d in (self.inbox, self.outbox, self.taken):
            d.mkdir(parents=True, exist_ok=True)
        readme = self.inbox / "README.txt"
        if not readme.exists():
            readme.write_text(__doc__.strip() + "\n", encoding="utf-8")

    def next(self) -> dict | None:
        """The oldest waiting request (moved aside so it runs once), or None."""
        files = sorted((f for f in self.inbox.iterdir() if f.is_file() and f.suffix.lower() in (".txt", ".json")
                        and f.name != "README.txt" and time.time() - f.stat().st_mtime > 1),
                       key=lambda f: f.stat().st_mtime)
        for f in files:
            try:
                raw = f.read_bytes()[:MAX_BYTES].decode("utf-8", errors="replace")
                taken = self.taken / f"{int(time.time())}-{f.name}"
                f.replace(taken)
            except OSError:
                continue   # still being written, or gone
            task = {"id": f.stem, "from": "another app", "text": raw.strip(), "project": ""}
            if f.suffix.lower() == ".json":
                try:
                    body = json.loads(raw)
                    task.update(text=str(body.get("text", "")).strip(), project=str(body.get("project", "")),
                                **{"from": str(body.get("from", "another app"))[:40]})
                except (ValueError, AttributeError):
                    self.finish(task, False, "QoreBit couldn't read this file: it isn't valid JSON.")
                    continue
            if not task["text"]:
                self.finish(task, False, "The request was empty.")
                continue
            task["text"] = task["text"][:8000]
            return task
        return None

    def finish(self, task: dict, ok: bool, answer: str, files_changed: int = 0, project: str = "") -> None:
        out = {"id": task["id"], "from": task.get("from"), "text": task.get("text", "")[:2000], "ok": ok,
               "answer": answer, "files_changed": files_changed, "project": project or task.get("project", ""),
               "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}
        tmp = self.outbox / f".{task['id']}.json.part"
        tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.outbox / f"{task['id']}.json")
