"""Mixed-AI software team: Claude, ChatGPT (Codex), Gemini, Grok and Meta Muse on one folder.

Subscription mode (no API credits):
    python run.py check                      # which AI apps are installed
    python run.py link C:/code/my-app        # connect Claude Code / Codex in that folder to the team
    then open Claude Code (or Codex) in C:/code/my-app and give it the task

API mode (needs API keys and credits):
    python run.py models gemini              # list models a provider offers you
    python run.py task C:/code/my-app "Add a --dry-run flag, with tests"
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from qoreteam import config as cfg

HERE = Path(__file__).parent.resolve()


def cmd_check(team_file: str) -> None:
    conf = cfg.load(team_file)
    ok = True
    seats = ([conf.lead] if conf.lead else []) + conf.workers
    for seat in seats:
        if seat.cli:
            try:
                out = subprocess.run([shutil.which(seat.cli[0]), "--version"], capture_output=True,
                                     text=True, timeout=30)
                version = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr).strip() else "installed"
            except Exception as e:
                version = f"installed, but `{seat.cli[0]} --version` failed: {e}"
            print(f"  {seat.name:<10} app {seat.cli[0]:<8} {version}")
    for skipped in conf.skipped:
        ok = False
        print(f"  left out: {skipped}")

    api_seats = [s for s in seats if not s.cli]
    if api_seats:
        from qoreteam.models import list_models
        for provider in {s.provider.name: s.provider for s in api_seats}.values():
            try:
                names = set(list_models(provider))
            except Exception as e:
                ok = False
                print(f"  {provider.name}: cannot list models ({type(e).__name__}: {str(e)[:200]})")
                continue
            for s in api_seats:
                if s.provider is provider:
                    found = s.model in names
                    ok &= found
                    print(f"  {s.name:<10} api {provider.name:<8} {s.model:<24} "
                          f"{'ok' if found else 'NOT FOUND - see: python run.py models ' + provider.name}")
    print("\nSign-in is checked when an app first runs: run each app once by itself and sign in.")
    sys.exit(0 if ok else 1)


def cmd_link(team_file: str, workspace: str) -> None:
    folder = Path(workspace).resolve()
    if not folder.is_dir():
        sys.exit(f"{folder} is not a folder")
    server = {"command": sys.executable,
              "args": [str(HERE / "mcp_server.py"), "--workspace", str(folder), "--team", str(Path(team_file).resolve())]}
    mcp_file = folder / ".mcp.json"
    data = json.loads(mcp_file.read_text(encoding="utf-8")) if mcp_file.exists() else {}
    data.setdefault("mcpServers", {})["team"] = server
    mcp_file.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Wrote {mcp_file}: Claude Code opened in that folder will offer the 'team' tools "
          "(approve the server the first time it asks).\n")
    print("For Codex as the lead instead, run once:")
    print("  codex mcp add team -- " + " ".join(f'"{a}"' for a in [server["command"], *server["args"]]))
    print("\nThen start the manager (Claude Opus 5.5) in that folder:")
    print(f'  cd "{folder}"')
    print("  claude --model claude-opus-5-5")
    print('and give it the job, for example: "Add a --dry-run flag to the CLI, with tests. '
          'Delegate to the team: cheapest employee that can do each part well."')


def cmd_models(team_file: str, provider_name: str) -> None:
    from qoreteam.models import list_models
    conf = cfg.load(team_file)
    provider = conf.providers.get(provider_name)
    if not provider:
        sys.exit(f"No provider {provider_name!r}; choose from {', '.join(conf.providers)}")
    print("\n".join(list_models(provider)))


def cmd_task(team_file: str, workspace: str, task: str | None) -> None:
    from qoreteam.team import Team
    folder = Path(workspace)
    if not folder.is_dir():
        sys.exit(f"{folder} is not a folder")
    conf = cfg.load(team_file)
    if not conf.lead:
        sys.exit('API mode needs a lead seat with role = "lead" on an API provider in team.toml.\n'
                 "With subscriptions, use `python run.py link <folder>` and chat with Claude Code or Codex.")
    if not conf.lead.available():
        sys.exit(f"The lead needs: {conf.lead.missing()}")
    for skipped in conf.skipped:
        print(f"\033[90mLeft out: {skipped}\033[0m")
    log_dir = HERE / "runs" / time.strftime("%Y%m%d-%H%M%S")
    team = Team(conf, folder, log_dir)
    who = ", ".join([team.lead.label, *(w.label for w in team.workers.values())])
    print(f"\033[90mTeam: {who}\nWorkspace: {folder.resolve()}\nLog: {log_dir}\033[0m\n")
    while True:
        if not task:
            try:
                task = input("\nYou -> Lead (Enter to quit): ").strip()
            except EOFError:
                break
            if not task:
                break
        team.ask(task)
        task = None
    print(f"\033[90mTranscript saved in {log_dir}\033[0m")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--team", default=str(HERE / "team.toml"), help="Team file (default team.toml)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="Check which apps/keys are ready")
    link = sub.add_parser("link", help="Connect Claude Code / Codex in a project folder to the team")
    link.add_argument("workspace")
    m = sub.add_parser("models", help="API mode: list the models a provider offers you")
    m.add_argument("provider")
    t = sub.add_parser("task", help="API mode: put the team to work on a folder")
    t.add_argument("workspace")
    t.add_argument("task", nargs="?")
    args = parser.parse_args()
    {"check": lambda: cmd_check(args.team),
     "link": lambda: cmd_link(args.team, getattr(args, "workspace", "")),
     "models": lambda: cmd_models(args.team, getattr(args, "provider", "")),
     "task": lambda: cmd_task(args.team, getattr(args, "workspace", ""), getattr(args, "task", None))}[args.cmd]()


if __name__ == "__main__":
    main()
