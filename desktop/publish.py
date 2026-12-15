"""Publish: put the website your team built on the internet, free, with GitHub Pages.

Only the website's files go out (pages, styles, scripts, pictures, fonts), never the project's
code, settings or secrets: they're copied into a separate public GitHub project named
"<project>-site", and GitHub serves them at https://<you>.github.io/<project>-site/.
"""

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from .github import _gh, _git, repo_name
from .preview import find_page
from .apps import NO_WINDOW

WEB_FILES = {".html", ".htm", ".css", ".js", ".mjs", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif",
             ".ico", ".bmp", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".webm", ".ogg", ".wav",
             ".m4a", ".glb", ".gltf", ".wasm", ".txt", ".xml", ".webmanifest", ".pdf"}
ALSO = {"manifest.json", "site.webmanifest", "CNAME"}
SKIP_DIRS = {"node_modules", ".git", ".qorebit", "__pycache__", ".venv", "venv", "env", ".next", ".cache",
             "tests", "test", "server", "backend", "api", "functions", "scripts"}
SKIP_NAMES = {"server.js", "server.mjs", "app.js.map"}
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}|"
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[bap]-[A-Za-z0-9-]{20,}|AIza[0-9A-Za-z_-]{35})")
BUILD_DIRS = ("dist", "build", "out", "_site")
MAX_BYTES = 200 * 1024 * 1024


def _run(args: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def site_folder(project: Path, log=lambda s: None) -> Path:
    """The folder holding the finished website, building it first if the project has a build step."""
    pkg = project / "package.json"
    if pkg.is_file():
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        npm = shutil.which("npm")
        if "build" in scripts and npm:
            if not (project / "node_modules").is_dir():
                log("Installing the project's packages…")
                _run([npm, "install"], project, 1200)
            log("Building the website…")
            out = _run([npm, "run", "build"], project, 1200)
            if out.returncode != 0:
                raise ValueError("The website didn't build. Ask Atlas to fix the build, then publish again.\n\n"
                                 + (out.stdout + out.stderr).strip()[-600:])
            for d in BUILD_DIRS:
                if (project / d / "index.html").is_file():
                    return project / d
    page = find_page(project)
    if not page:
        raise ValueError("There's no website here to publish yet (no index.html). Ask Atlas to build one first.")
    return (project / page).parent


def web_files(folder: Path) -> list[Path]:
    """The files that make up the website, nothing else."""
    out, total = [], 0
    for f in sorted(folder.rglob("*")):
        rel = f.relative_to(folder)
        if any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts[:-1]) or not f.is_file():
            continue
        if f.name.startswith(".") or f.name in SKIP_NAMES or ".config." in f.name \
                or not (f.suffix.lower() in WEB_FILES or f.name in ALSO):
            continue
        if f.suffix.lower() in {".html", ".htm", ".js", ".mjs", ".txt", ".xml", ".json"} and f.stat().st_size < 5_000_000:
            if SECRET.search(f.read_text(encoding="utf-8", errors="ignore")):
                raise ValueError(f"{rel} looks like it contains a password or secret key, so it wasn't published. "
                                 "Ask Atlas to move secrets out of the website's files, then publish again.")
        total += f.stat().st_size
        if total > MAX_BYTES:
            raise ValueError("The website is over 200 MB: too big for free publishing.")
        out.append(f)
    if not any(f.name.lower() == "index.html" and f.parent == folder for f in out):
        raise ValueError("The website needs an index.html (its front page).")
    return out


class Publisher:
    def __init__(self, home: Path, github):
        self.home, self.github = home, github
        self.file = home / "published.json"

    def records(self) -> dict:
        try:
            return json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}
        except (OSError, ValueError):
            return {}

    def info(self, project: str) -> dict:
        return self.records().get(project, {})

    def preview(self, project: str) -> dict:
        """What would be published, for the confirmation."""
        folder = Path(project)
        pkg_build = (folder / "package.json").is_file() and '"build"' in (folder / "package.json").read_text(
            encoding="utf-8", errors="ignore")
        if pkg_build:
            return {"name": repo_name(folder) + "-site", "files": None, "build": True}
        files = web_files(site_folder(folder))
        return {"name": repo_name(folder) + "-site", "files": len(files), "build": False}

    def start(self, project: str, extra: dict[str, str] | None = None) -> None:
        folder = Path(project or "")
        if not folder.is_dir():
            raise ValueError("Choose a project first.")
        self.github._start("publish", self._publish, folder, extra or {})

    def _publish(self, folder: Path, extra: dict[str, str]) -> dict:
        log = self.github._log
        site = site_folder(folder, log)
        files = web_files(site)
        who = _gh("api", "user", "--jq", '.login + " " + (.id|tostring)', timeout=30)
        parts = who.stdout.split()
        if who.returncode != 0 or len(parts) != 2:
            raise RuntimeError("Sign in to GitHub first (the GitHub button at the top).")
        owner, uid = parts
        name = repo_name(folder) + "-site"
        repo = f"{owner}/{name}"
        if _gh("repo", "view", repo, "--json", "name", timeout=60).returncode != 0:
            log(f"Creating {repo}…")
            self.github._step(_gh("repo", "create", name, "--public", "--description",
                                  f"The website for {folder.name}, published with QoreBit", timeout=120),
                              "Creating the website's home on GitHub")
        work = self.home / "publish" / name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        for f in files:
            dest = work / f.relative_to(site)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
        for rel, text in extra.items():  # e.g. the team page
            (work / rel).write_text(text, encoding="utf-8")
        (work / ".nojekyll").write_text("", encoding="utf-8")
        _git(work, "init", "-b", "main")
        _git(work, "config", "user.name", owner)
        _git(work, "config", "user.email", f"{uid}+{owner}@users.noreply.github.com")
        _git(work, "add", "-A")
        self.github._step(_git(work, "commit", "-m", "Published with QoreBit"), "Preparing the website")
        _git(work, "remote", "add", "origin", f"https://github.com/{repo}.git")
        log("Uploading the website…")
        self.github._step(_git(work, "push", "-f", "origin", "main", timeout=600), "Uploading the website")
        pages = _gh("api", "-X", "POST", f"repos/{repo}/pages", "-f", "source[branch]=main", "-f", "source[path]=/",
                    timeout=60)
        if pages.returncode != 0 and "409" not in (pages.stderr + pages.stdout) \
                and "already" not in (pages.stderr + pages.stdout).lower():
            log(pages.stderr)
        url = _gh("api", f"repos/{repo}/pages", "--jq", ".html_url", timeout=60).stdout.strip() \
            or f"https://{owner.lower()}.github.io/{name}/"
        recs = self.records()
        recs[str(folder)] = {"url": url, "repo": f"https://github.com/{repo}", "t": time.time(), "files": len(files)}
        self.file.write_text(json.dumps(recs, indent=2), encoding="utf-8")
        return {"url": url, "site": url, "message": f"Published! It can take a minute before {url} shows the newest version."}
