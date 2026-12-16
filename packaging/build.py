"""Builds the Windows app folder, build/QoreBit, from this repo. Run on Windows (CI does).

    build/QoreBit/python/   Python's official embeddable package + the app's libraries
    build/QoreBit/app/      the app (QoreBit.pyw starts it)

Nothing needs installing on the user's PC: the folder carries its own Python.
"""

import io
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "QoreBit"
APP_FILES = ["QoreBit.pyw", "mcp_server.py", "run.py", "team.toml", "README.md", "qoreteam", "desktop"]


def main() -> None:
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        sys.exit("Build on 64-bit Windows: the bundled Python and libraries are Windows builds.")
    if OUT.exists():
        shutil.rmtree(OUT)
    py = OUT / "python"
    version = platform.python_version()
    url = f"https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
    print("Downloading", url)
    with urllib.request.urlopen(url, timeout=120) as r:
        zipfile.ZipFile(io.BytesIO(r.read())).extractall(py)

    # The embeddable Python only looks where its ._pth file says: add the libraries and the app.
    pth = next(py.glob("python3*._pth"))
    stdlib_zip = pth.stem + ".zip"
    pth.write_text(f"{stdlib_zip}\n.\nLib\\site-packages\n..\\app\nimport site\n", encoding="utf-8")

    site = py / "Lib" / "site-packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-compile", "--disable-pip-version-check",
                    "--target", str(site), "-r", str(ROOT / "packaging" / "requirements-app.txt")], check=True)

    app = OUT / "app"
    app.mkdir(parents=True)
    for name in APP_FILES:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, app / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, app / name)
    shutil.copy2(ROOT / "packaging" / "qorebit.ico", OUT / "qorebit.ico")
    # The installed app compares this with the newest release to offer updates.
    version = os.environ.get("QOREBIT_VERSION") or sys.exit("Set QOREBIT_VERSION (e.g. 0.1.6)")
    (app / "VERSION").write_text(version + "\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"Built QoreBit {version} in {OUT} ({size:.0f} MB) with Python {platform.python_version()}")


if __name__ == "__main__":
    main()
