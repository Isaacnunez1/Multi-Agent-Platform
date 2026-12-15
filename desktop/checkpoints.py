"""Undo for everything the team does: a snapshot of the project before and after each task.

Snapshots live in QoreBit's own data folder (a private Git history per project), so they work
for any folder, with or without Git, and never touch the project's own Git history.
"""

import hashlib
import shutil
import subprocess
import threading
from pathlib import Path

from .apps import run

EXCLUDE = """.git/
.qorebit/
node_modules/
.venv/
venv/
__pycache__/
*.pyc
dist/
build/
.next/
*.log
.DS_Store
Thumbs.db
"""


class Checkpoints:
    def __init__(self, home: Path):
        self.root = home / "snapshots"
        self.lock = threading.Lock()

    def _dir(self, project: str) -> Path:
        return self.root / hashlib.sha256(str(Path(project).resolve()).lower().encode()).hexdigest()[:16]

    def _git(self, project: str, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
        return run([shutil.which("git") or "git", f"--git-dir={self._dir(project)}", f"--work-tree={project}",
                    "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "user.name=QoreBit",
                    "-c", "user.email=qorebit@localhost", *args], timeout=timeout)

    def available(self) -> bool:
        return bool(shutil.which("git"))

    def _ready(self, project: str) -> None:
        d = self._dir(project)
        if not (d / "HEAD").exists():
            d.mkdir(parents=True, exist_ok=True)
            run([shutil.which("git") or "git", "init", "--bare", "-q", str(d)], timeout=60)
            (d / "info").mkdir(exist_ok=True)
            (d / "info" / "exclude").write_text(EXCLUDE, encoding="utf-8")
            (d / "project.txt").write_text(str(project), encoding="utf-8")

    def snapshot(self, project: str, label: str) -> str:
        """Records the folder as it is now. Returns the snapshot id ("" if it couldn't)."""
        if not (self.available() and project and Path(project).is_dir()):
            return ""
        with self.lock:
            try:
                self._ready(project)
                self._git(project, "add", "-A", "--", ".")
                self._git(project, "commit", "-q", "--allow-empty", "--no-verify", "-m", label[:200])
                out = self._git(project, "rev-parse", "HEAD")
                return out.stdout.strip() if out.returncode == 0 else ""
            except (OSError, subprocess.TimeoutExpired):
                return ""

    def changes(self, project: str, before: str, after: str) -> list[dict]:
        """What changed between two snapshots: [{"path", "status": added|changed|removed, "add", "del"}]."""
        if not (before and after) or before == after:
            return []
        status = self._git(project, "diff", "--name-status", "-M", before, after).stdout
        nums = {}
        for line in self._git(project, "diff", "--numstat", "-M", before, after).stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                nums[parts[-1]] = (parts[0], parts[1])
        out = []
        for line in status.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            code, path = parts[0][:1], parts[-1]
            kind = {"A": "added", "D": "removed", "R": "renamed"}.get(code, "changed")
            add, rem = nums.get(path, ("0", "0"))
            out.append({"path": path, "status": kind, "add": int(add) if add.isdigit() else 0,
                        "del": int(rem) if rem.isdigit() else 0})
        return out

    def restore(self, project: str, target: str, current: str) -> list[str]:
        """Puts the folder back as it was at `target`, removing files that appeared since.
        Returns the files it touched."""
        if not (target and current):
            raise ValueError("There's nothing to undo here.")
        with self.lock:
            self._git(project, "add", "-A", "--", ".")
            touched = self._git(project, "diff", "--name-only", "--no-renames", target).stdout.split("\n")
            added = self._git(project, "diff", "--name-only", "--no-renames", "--diff-filter=A", target).stdout.split("\n")
            for rel in filter(None, added):
                f = Path(project) / rel
                try:
                    f.unlink()
                except OSError:
                    pass
            has_files = bool(self._git(project, "ls-tree", "-r", "--name-only", target).stdout.strip())
            out = self._git(project, "checkout", target, "--", ".") if has_files else None
            if out is not None and out.returncode != 0:
                raise RuntimeError("Couldn't put the files back: " + (out.stderr or out.stdout).strip()[:300])
            self._git(project, "reset", "-q", "--soft", target)
            return [t for t in touched if t]
