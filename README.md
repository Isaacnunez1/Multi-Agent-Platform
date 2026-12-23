# Multi-Agent Platform

A software team made of different AIs: **Claude, ChatGPT (Codex), Gemini, Grok and Meta's Muse**.
They work together on one project folder on your PC.

**It runs on the subscriptions you already have, with no API credits.** Each AI joins through
its own official command-line app, signed in with your normal account. Usage counts against
each plan's limits.

## Get the app: QoreBit, by Noctera (Windows)

1. Open the [Releases page](https://github.com/Isaacnunez1/Multi-Agent-Platform/releases), download
   **QoreBit-Setup-….exe** and run it. It installs for your user only, with no admin prompt, and
   brings its own Python, so there is nothing else to install first.
   The first time, Windows may say "Windows protected your PC": click **More info**, then
   **Run anyway**. The app isn't signed with a paid certificate, so Windows doesn't know it yet.
2. QoreBit opens on **Settings**:
   - **Claude** (needed): press **Install**, then **Sign in** and finish in your browser.
   - **ChatGPT** (optional, for the GPT employees): press **Install**, then **Sign in** and choose
     "Sign in with ChatGPT". If Node.js is missing, the app installs it first through winget.
   - **Project folder**: press **Browse** and pick the folder the team works in.
3. Type what you want in the chat. The manager hands out the work and you watch each
   employee work on the right.

**Hire more AIs:** press **Hire**. Each AI (Gemini, Grok, Muse) has a card with two buttons:
**Install**, then **Sign in**. When it's ready it joins the team; the manager announces it in the
chat with the position it's best at (Reviewer, Engineer, Idea person…). Nobody is replaced.

**Save to GitHub:** press **Save to GitHub** at the top. Three steps: get the GitHub tools
(one button), sign in to GitHub in your browser, and give the project a private home on GitHub.
After that, **Save now** saves on demand, and QoreBit saves automatically after each finished
task (you can turn that off). A `.gitignore` keeps files like `.env` off GitHub.

**Its own GitHub sign-in:** QoreBit keeps its GitHub account apart from the one the computer uses.
On a work computer, your work account never shows up in QoreBit, nothing QoreBit creates, saves or
publishes can land on it, and signing in or out in QoreBit doesn't change the computer's account. To
rule an account out for good, even if the browser picks it by mistake, add its name to `settings.json`
in `%APPDATA%\QoreBit`: `"github_keep_out": ["my-work-account"]`. The Claude employees also leave out
the computer's personal Claude setup (`~/.claude`: instructions, hooks, skills, connectors and notes).
Give them rules in QoreBit's handbook or in the project's own `CLAUDE.md` instead.

**On every computer:** in Settings, turn on **Your QoreBit on every computer** with the same GitHub
account on each computer. Your chats (with Pinned), meetings, handbook, decisions and the employees
you made are kept in a private `qorebit-sync` project on that account and brought in when QoreBit
starts, every two minutes, after each task and when it closes. Projects come along through Save to
GitHub: a chat whose project isn't on this computer yet offers to download it. Atlas gets a recap of
a chat that was continued on another computer.

**Plan usage:** the right side shows how much of your Claude and ChatGPT plans you've used,
for the next few hours and for the week, and when each resets. It's read from the Claude and
Codex apps themselves and costs nothing.

**Where your things live:** settings, your own `team.toml` and conversation logs are in
`%APPDATA%\QoreBit`. **Edit the team file** (in Settings) opens your `team.toml`; after saving
it, press **Check again**. Updates keep them.

**What the manager can do in the app:** it reads your project and hands out work. It can't edit
files or run commands itself, and it can't ask you for permission mid-task, so everything is
done by employees. They edit files in the project folder; Codex employees run commands inside
Codex's workspace sandbox.

The rest of this page covers using the team from a terminal instead of the app, how the team
works, and how to change it.

## How it's organized: a company

**Claude Opus 5.5 is the manager (the CEO).** It's the Claude Code session you chat with. It
plans, splits the work, picks who does each part, makes the hard calls and checks the
result. It doesn't clean the floors: reading piles of files, boilerplate, running tests and
simple edits go to cheaper employees.

**The employees are different tiers of each AI**, cheapest first:

| Employee | Plan it uses | Cost | Good at |
|---|---|---|---|
| Haiku Scout | Claude | 1 | Reading, searching, summarising the codebase (read-only) |
| Haiku Clerk | Claude | 1 | Simple, clearly specified edits, docs, formatting |
| GPT Light | ChatGPT | 2 | Quick fixes, running builds and tests |
| Sonnet | Claude | 3 | Everyday features, fixes, reviews |
| GPT Medium | ChatGPT | 3 | Features and tests (can run commands) |
| GPT High | ChatGPT | 5 | Harder features, debugging by running code |
| Opus | Claude | 6 | Hardest pieces: architecture, tricky bugs |
| GPT Extra High | ChatGPT | 8 | Deepest thinking; rare, very hard jobs |
| Gemini / Grok / Muse | their own | 2-3 | Joined automatically once you install their apps |

The GPT employees are the same model (the one Codex uses by default for your ChatGPT plan) at four thinking intensities: low,
medium, high and extra high.

**How the manager chooses:** it gives each job to the cheapest employee who can do it well,
and only moves a job up a tier if the cheaper result is weak. It spreads work across your
Claude and ChatGPT plans, and if one plan hits its usage limit, it switches to the other.
The costs are estimates in `team.toml`: tune them to how fast each plan runs out for you.

**Its tools:**
- `team_members`: the list above.
- `delegate`: give an employee an assignment. It runs in the background, and several can
  run in parallel.
- `consult`: ask several employees the same question.
- `results`: collect their reports.

## Setup without the app (terminal)

1. **Install Python 3.11 or newer**, then the requirements from this folder:
   ```bash
   pip install -r requirements.txt
   ```
2. **Install the apps you want and sign in to each once.** Open each one in a terminal and
   follow its sign-in. Teammates whose app isn't installed are simply left out.
   - Claude Code: `claude` (sign in with your Claude account)
   - Codex: `codex` → "Sign in with ChatGPT"
   - Antigravity: `agy` (sign in with Google)
   - Grok Build: `grok login`
   - Muse Code: `muse` → browser sign-in
3. **Check** which apps are found:
   ```bash
   python run.py check
   ```
4. **Connect a project:**
   ```bash
   python run.py link C:/code/my-app
   ```
   This adds the team to `C:/code/my-app/.mcp.json`, so Claude Code opened there can use it.
   It also prints a one-line command if you'd rather lead with Codex.

## Use it

Start the manager in your project folder (approve the `team` server the first time):

```bash
claude --model claude-opus-5-5
```

Then give it the job, for example:

> Add a --dry-run flag to the CLI, with tests. Delegate to the team.

The manager picks the employees, briefs each one, runs pieces in parallel, checks the
results, and tells you who did what. You can also steer it: "have Haiku Scout map the
codebase first" or "use GPT High for the parser". Everything is logged in `runs/<time>/log.jsonl` in this folder.

## Tuning a teammate

Each teammate is a block in `team.toml`:

```toml
[[agents]]
name = "Tester"
about = "Writes and runs tests..."      # the lead reads this to decide whom to use
cli = ["grok", "-p", "{prompt}"]        # how to run the app once, without a chat window
read_only = false                        # true = told to change nothing
```

- Swap AIs between roles, rename seats, or add more by copying a block.
- The apps change their flags often. If a teammate fails, run `<app> --help` and adjust its
  `cli` line. Some flags are marked *check* in `team.toml`: the flag that lets an app edit
  files without asking in headless mode differs per app.
- On Windows, apps installed with npm are `.cmd` scripts. For those, use `stdin = true` and
  leave `{prompt}` out of `cli` (the program refuses otherwise, for safety).

## Fair use

Use your own accounts, for your own work, through each company's official app; that's what
these apps are for. Don't share your logins with other people. If you later sell this as a
product, each customer signs in with their own accounts or uses their own API keys.

## API mode (optional)

If you ever buy API credits, seats can call each AI's API directly, and `python run.py task`
runs a lead on the API with its own shared tools. See the bottom of `team.toml`. That mode uses
`qoreteam/models.py` (adapters for Anthropic, OpenAI Responses and Chat Completions) and
`qoreteam/tools.py` (shared tools confined to the project folder).

## Tests

Offline, no accounts needed: fake versions of each API, a fake AI app standing in for the real
apps, and a full run of the team server through a real MCP client.

```bash
python -m pytest tests -q
```

## Files

- `team.toml`: the teammates.
- `mcp_server.py`: the team tools the lead app uses.
- `qoreteam/cli.py`: runs a teammate's app.
- `qoreteam/team.py`, `qoreteam/models.py`, `qoreteam/tools.py`: team logic and API mode.
- `run.py`: `check`, `link`, and the API-mode commands.
- `QoreBit.pyw`: starts the desktop app (a window over a local server only it can talk to).
- `desktop/`: the app: setup checks and installs (`apps.py`), the manager runner (`manager.py`),
  plan usage (`usage.py`), saving to GitHub (`github.py`), updates (`updater.py`), the local
  server (`server.py`) and the window (`ui/`, with the Cormorant Garamond and Inter fonts under
  the SIL Open Font License).
- `packaging/`: how the Windows installer is built (`build.py`, `QoreBit.iss`).
- `.github/workflows/windows-app.yml`: builds and tests the installer on Windows for every push
  and publishes it on the Releases page (the newest is always under "Latest").
