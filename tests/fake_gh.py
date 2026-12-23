"""Stands in for GitHub's command-line app (gh). GitHub itself is a folder: hub/<account>/<project>.git.

Like the real one (2.80+): who you are comes from hosts.yml in GH_CONFIG_DIR (else the computer's own
folder), and the keys sit in one vault shared by the whole computer, stored by account name. It also
has the real one's trap: with no key under the account's name, it quietly uses the one used last.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

WORLD = Path(os.environ["FAKE_GH"])
HUB, VAULT = WORLD / "hub", WORLD / "vault.json"
folder = Path(os.environ.get("GH_CONFIG_DIR") or Path(os.environ["APPDATA"]) / "GitHub CLI")
hosts = folder / "hosts.yml"
text = hosts.read_text(encoding="utf-8") if hosts.exists() else ""
users = re.findall(r'^ {8}"?([\w-]+)"?:', text, re.M)
active = (re.findall(r'^ {4}user: "?([\w-]+)"?', text, re.M) or [""])[0]
vault = json.loads(VAULT.read_text())
acts_as = active if active in vault else vault.get("last used", "")
args = sys.argv[1:]


def option(name):
    return args[args.index(name) + 1] if name in args else ""


def save(users, active):
    folder.mkdir(parents=True, exist_ok=True)
    hosts.write_text("github.com:\n    git_protocol: https\n    users:\n" + "".join(f"        {u}:\n" for u in users) +
                     f"    user: {active}\n" if users else "{}\n", encoding="utf-8")


def git_for_everything():     # what the real app does to the git settings when you sign in
    key = "credential.https://github.com.helper"
    subprocess.run(["git", "config", "--global", "--replace-all", key, ""], check=True)
    subprocess.run(["git", "config", "--global", "--add", key, "!gh auth git-credential"], check=True)


with (WORLD / "calls.txt").open("a", encoding="utf-8") as f:
    f.write(f"{active}: {' '.join(args)}\n")
if args[0] not in ("auth", "--version") and not users:
    sys.exit("To get started with GitHub CLI, please run:  gh auth login")
if args == ["--version"]:
    print(f"gh version {(WORLD / 'version.txt').read_text()} (2026-11-17)")
elif args[:2] == ["auth", "status"]:
    for u in users:
        print(f"  ✓ Logged in to github.com account {u} (keyring)\n  - Active account: {str(u == active).lower()}")
    sys.exit(0 if users else 1)
elif args[:2] == ["auth", "login"]:
    new = (WORLD / "browser.txt").read_text()
    print("! One-time code (AB12-CD34) copied to clipboard\nOpen this URL to continue: https://github.com/login/device")
    vault[new], vault["last used"] = f"new-key-of-{new}", new
    VAULT.write_text(json.dumps(vault))
    save([*[u for u in users if u != new], new], new)
    git_for_everything()
elif args[:2] == ["auth", "setup-git"]:
    git_for_everything()
elif args[:2] == ["auth", "switch"]:
    if option("--user") not in users:
        sys.exit("no accounts matched that criteria")
    save(users, option("--user"))
    VAULT.write_text(json.dumps({**vault, "last used": option("--user")}))
elif args[:2] == ["auth", "token"]:
    if option("--user") not in vault:
        sys.exit(f"no oauth token found for github.com account {option('--user')}")
    print(vault[option("--user")])
elif args[:2] == ["auth", "logout"]:
    gone = option("--user")
    vault.pop(gone, None)
    VAULT.write_text(json.dumps(vault))
    left = [u for u in users if u != gone]
    save(left, active if active in left else (left or [""])[0])
elif args[:2] == ["auth", "git-credential"]:
    if args[2:] == ["get"] and acts_as:
        print(f"username={acts_as}\npassword={vault[acts_as]}")
elif args[:2] == ["api", "user"]:
    print(acts_as, {"isaac-work": 100, "isaac-home": 111}.get(acts_as, 122))
elif args[:2] == ["repo", "view"]:
    sys.exit(0 if (HUB / f"{args[2]}.git").is_dir() else 1)
elif args[:2] == ["repo", "create"]:
    there = HUB / acts_as / f"{args[2]}.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(there)], check=True)
    if "--push" in args:
        subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{acts_as}/{args[2]}.git"], check=True)
        subprocess.run(["git", "push", "-q", "-u", "origin", "HEAD"], check=True)
