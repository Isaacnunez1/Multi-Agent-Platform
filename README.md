# Multi-Agent Platform

A software team made of different AIs: **Claude, ChatGPT (Codex), Gemini, Grok and Meta's Muse**.
They work together on one project folder on your PC.

**It runs on the subscriptions you already have, with no API credits.** Each AI joins through
its own official command-line app, signed in with your normal account. Usage counts against
each plan's limits.

| Teammate | App | Sign in with |
|---|---|---|
| **Coder** | Codex CLI (`codex`) | your ChatGPT plan |
| **Reviewer** | Antigravity CLI (`agy`) | your Google account (Gemini) |
| **Tester** | Grok Build (`grok`) | SuperGrok or X Premium+ |
| **Muse** | Muse Code (`muse`) | your Meta Model API account + a Muse Code plan |
| **Claude** | Claude Code (`claude`) | your Claude Pro/Max plan |

**The lead is the app you chat with:** Claude Code (or Codex). It gets four extra tools:

- `team_members`: who's available and what each is good at.
- `delegate(agent, task)`: hand a teammate an assignment. It runs in the background, and
  several can run in parallel.
- `consult(agents, question)`: ask several teammates the same question, for options, a
  second opinion or a challenge to a plan.
- `results(job_ids)`: collect their reports.

You talk to one AI; it runs the team.

## Setup (once)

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

Open Claude Code in your project folder (approve the `team` server the first time) and ask,
for example:

> Use the team. Have Coder add a --dry-run flag to the CLI, have Tester cover it with tests,
> then ask Reviewer and Muse to review the change. Fix what they find.

The lead briefs each teammate, runs pieces in parallel, checks their reports against the
code, and tells you the outcome. Everything is logged in `runs/<time>/log.jsonl` in this folder.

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
`mixteam/models.py` (adapters for Anthropic, OpenAI Responses and Chat Completions) and
`mixteam/tools.py` (shared tools confined to the project folder).

## Tests

Offline, no accounts needed: fake versions of each API, a fake AI app standing in for the real
apps, and a full run of the team server through a real MCP client.

```bash
python -m pytest tests -q
```

## Files

- `team.toml`: the teammates.
- `mcp_server.py`: the team tools the lead app uses.
- `mixteam/cli.py`: runs a teammate's app.
- `mixteam/team.py`, `mixteam/models.py`, `mixteam/tools.py`: team logic and API mode.
- `run.py`: `check`, `link`, and the API-mode commands.
