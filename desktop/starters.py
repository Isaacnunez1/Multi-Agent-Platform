"""Ready-made starts: new projects from a template, and quick actions for the team."""

import base64
import re
import time
from pathlib import Path

DONE = (" Keep it small, clean and working. When it's done, tell me in two or three plain sentences what was "
        "made and exactly how to open or run it.")

TEMPLATES = {
    "blank": {"title": "Blank", "about": "An empty folder. Tell Atlas what to make.", "prompt": ""},
    "website": {"title": "Website", "about": "A polished one-page site that opens with a double-click.",
                "prompt": "Build a polished, responsive one-page website called '{name}': plain HTML, CSS and a little "
                          "JavaScript, with index.html at the top of the folder and no build step, so it opens by "
                          "double-clicking. Elegant, modern design with realistic placeholder content and a README."},
    "app": {"title": "Mobile app", "about": "A phone app starter you can try on your own phone.",
            "prompt": "Create a starter mobile app called '{name}' with Expo (React Native): a home screen, a second "
                      "screen and simple navigation, with a clean look. Add a README that explains, step by step for a "
                      "beginner, how to run it and open it on a phone with the Expo Go app."},
    "discord": {"title": "Discord bot", "about": "A friendly bot for your server, with simple commands.",
                "prompt": "Create a Discord bot called '{name}' in Python with discord.py: a few slash commands "
                          "(/hello, /roll, /poll), the token read from a .env file (add .env.example, never a real "
                          "token), and a README explaining how to create the bot on Discord and run it."},
    "trading": {"title": "Trading tool", "about": "A watchlist and chart dashboard that runs on sample data.",
                "prompt": "Create '{name}', a small stock watchlist and chart dashboard in Python with Streamlit: add "
                          "and remove tickers, a price chart with moving averages, and simple alerts. It must run with "
                          "sample data out of the box (no keys); live data can be optional. README with how to run it."},
    "extension": {"title": "Chrome extension", "about": "A browser add-on for Chrome and Edge.",
                  "prompt": "Create a Chrome/Edge extension called '{name}' (Manifest V3) with a neat popup that does "
                            "something useful, like saving the current tab to a reading list. README with how to load "
                            "it in Edge or Chrome (Developer mode, Load unpacked)."},
    "game": {"title": "Browser game", "about": "A small game you can play right away.",
             "prompt": "Make a small, fun browser game called '{name}' in one index.html (HTML canvas and "
                       "JavaScript, no build step): a start screen, score, increasing difficulty and a game-over "
                       "screen, with a nice look. It should open by double-clicking index.html."},
    "script": {"title": "Python script", "about": "A handy little program, with tests.",
               "prompt": "Create '{name}', a small, useful Python command-line tool, with tests and a README. Ask me "
                         "in one line what it should do if the name doesn't make that clear, otherwise just build it."},
}

ACTIONS = {
    "bughunt": ("Bug hunt: have the team use this project like a real person would. Run it and its tests, try its "
                "main features and some odd inputs, and find what breaks. Fix each real problem (with a test where "
                "it makes sense) and have a reviewer check the fixes. Then tell me in plain words what you found "
                "and fixed, one line each."),
    "explain": ("Explain this project to me in plain words: what it is, how it's organised, how to run it, and "
                "anything that looks broken, risky or unsafe. Use a scout; don't change any files. Keep it short."),
    "meeting": ("Hold a team meeting about: {topic}. Don't change any files.\n"
                "Round 1: use consult once to ask three or four teammates with different positions (mix Claude and "
                "GPT people when you can; cheap and middle tiers are fine; never Fable unless I asked) for their "
                "view in two or three plain sentences.\n"
                "Round 2: use consult once more with the same teammates: tell them in a few lines what the others "
                "said, and ask each to agree or push back in two sentences and say what they would decide.\n"
                "Then answer me in exactly this shape, nothing before or after it:\n"
                "Resolution: <the decision, one sentence>\n"
                "Why: <one sentence>\n"
                "Next steps:\n- <step>\n- <step> (at most three)\n"
                "Votes: <Name: agrees | Name: has a concern, a few words why> (one line, separated by ' · ')"),
    "explore": ("This is {repo}, a project from GitHub I want to understand. Have a scout read it, then tell me in "
                "plain words: what it does, how it works, how to run it, and whether it looks safe to use (anything "
                "that sends data somewhere, runs downloaded code or asks for keys). Don't change any files."),
}


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 ._-]+", "", name).strip(" .")[:60] or "New project"


def new_folder(base: Path, name: str) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    folder, n = base / slug(name), 2
    while folder.exists() and any(folder.iterdir()):
        folder, n = base / f"{slug(name)} {n}", n + 1
    folder.mkdir(parents=True, exist_ok=True)
    return folder


IMAGE = re.compile(r"data:image/(png|jpeg|jpg|gif|webp);base64,(.+)", re.S)


def save_attachment(project: str, data_url: str) -> str:
    """Saves a pasted or dropped picture in the project (kept out of Git). Returns its path in the project."""
    m = IMAGE.fullmatch((data_url or "").strip())
    if not (project and Path(project).is_dir() and m):
        raise ValueError("Only pictures (PNG, JPG, GIF, WebP) can be attached.")
    raw = base64.b64decode(m.group(2), validate=False)
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("That picture is too big (12 MB at most).")
    folder = Path(project) / ".qorebit" / "attachments"
    folder.mkdir(parents=True, exist_ok=True)
    exclude = Path(project) / ".git" / "info" / "exclude"
    try:
        if exclude.parent.is_dir() and ".qorebit/" not in (exclude.read_text(encoding="utf-8") if exclude.exists() else ""):
            with exclude.open("a", encoding="utf-8") as f:
                f.write("\n.qorebit/\n")
    except OSError:
        pass
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{len(list(folder.iterdir())) + 1}.{m.group(1).replace('jpeg', 'jpg')}"
    (folder / name).write_bytes(raw)
    return f".qorebit/attachments/{name}"
