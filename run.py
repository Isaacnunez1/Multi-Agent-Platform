"""Mixed-AI software team: Claude, ChatGPT, Gemini, Grok and Meta Muse on one folder.

    python run.py check                               # keys set? model names valid?
    python run.py models gemini                       # list models a provider offers you
    python run.py task C:/code/my-app "Add a --dry-run flag, with tests"
    python run.py task C:/code/my-app                 # start with no task: chat with the lead

The lead plans and delegates; you watch every hand-off live, approve commands, and can
keep talking to the lead after each answer. Logs go to runs/<time>/.
"""

import argparse
import sys
import time
from pathlib import Path

from mixteam import config as cfg
from mixteam.models import list_models
from mixteam.team import Team

HERE = Path(__file__).parent


def cmd_check(team_file: str) -> None:
    conf = cfg.load(team_file)
    ok = True
    seats = [conf.lead, *conf.workers]
    print(f"Lead: {conf.lead.name}. Teammates available: {', '.join(s.name for s in conf.workers) or 'none'}")
    for skipped in conf.skipped:
        print(f"  left out: {skipped}")
    for provider in {s.provider.name: s.provider for s in seats}.values():
        try:
            names = set(list_models(provider))
        except Exception as e:
            ok = False
            print(f"  {provider.name}: cannot list models ({type(e).__name__}: {str(e)[:200]})")
            continue
        for s in seats:
            if s.provider is provider:
                found = s.model in names
                ok &= found
                print(f"  {s.name:<10} {provider.name:<8} {s.model:<24} {'ok' if found else 'NOT FOUND - see: python run.py models ' + provider.name}")
    sys.exit(0 if ok else 1)


def cmd_models(team_file: str, provider_name: str) -> None:
    conf = cfg.load(team_file)
    provider = conf.providers.get(provider_name)
    if not provider:
        sys.exit(f"No provider {provider_name!r}; choose from {', '.join(conf.providers)}")
    print("\n".join(list_models(provider)))


def cmd_task(team_file: str, workspace: str, task: str | None) -> None:
    folder = Path(workspace)
    if not folder.is_dir():
        sys.exit(f"{folder} is not a folder")
    conf = cfg.load(team_file)
    for skipped in conf.skipped:
        print(f"\033[90mLeft out (no key): {skipped}\033[0m")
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
    sub.add_parser("check", help="Check keys and model names")
    m = sub.add_parser("models", help="List the models a provider offers you")
    m.add_argument("provider")
    t = sub.add_parser("task", help="Put the team to work on a folder")
    t.add_argument("workspace", help="The project folder the agents work in")
    t.add_argument("task", nargs="?", help="What to do (omit to type it in)")
    args = parser.parse_args()
    if args.cmd == "check":
        cmd_check(args.team)
    elif args.cmd == "models":
        cmd_models(args.team, args.provider)
    else:
        cmd_task(args.team, args.workspace, args.task)


if __name__ == "__main__":
    main()
