# Multi-Agent Platform

A software team made of different AIs: **Claude, ChatGPT, Gemini, Grok and Meta's Muse**.
They work together on one project folder on your PC, using the same tools.

| Seat | Default AI | Does | Tools |
|---|---|---|---|
| **Lead** | Claude Opus 5.5 | Talks to you, plans, delegates, checks every report against the code, delivers | all |
| **Coder** | ChatGPT (GPT-5.5) | Makes one well-scoped change | all |
| **Reviewer** | Gemini | Reviews code; read-only | list, read, search |
| **Tester** | Grok | Writes and runs tests | all |
| **Muse** | Meta Muse Spark | Second opinion on design and edge cases; read-only | list, read, search |

Any seat can run on any provider: change `provider` and `model` in `team.toml`. Add seats
by copying an `[[agents]]` block.

## How they collaborate

- **delegate**: the Lead hands a teammate a self-contained assignment and gets its report
  back. Several assignments in one turn run **in parallel**. If one agent gets two at once,
  a fresh copy of it takes the second.
- **consult**: the Lead asks several teammates the same question at once (a roundtable),
  e.g. "Muse and Reviewer: what could go wrong with this plan?", and weighs the answers.
- Everyone shares the folder, not each other's conversation, so briefs and reports carry the
  file paths and context. Each agent remembers its own earlier assignments.
- If one AI is down, or its key is wrong, that agent reports the error and the Lead gives
  the work to someone else.

## Tools (the same for every AI)

`list_files`, `read_file`, `write_file`, `edit_file`, `search`, `run_command`. Paths can't leave
the project folder. **Every command needs your OK** (`Allow? [y/N]`) unless you set
`commands = "auto"` in `team.toml`. If the folder is a git repo, the Lead works on a
`team/<topic>` branch and commits, and doesn't push unless you ask.

## Setup

You need Python 3.11 or newer.

```bash
pip install -r requirements.txt
```

Set a key for each AI you want on the team. Seats without a key are left out, so you can start
with Claude alone and add the others later.

| AI | Environment variable | Get a key at |
|---|---|---|
| Claude | `ANTHROPIC_API_KEY` (or run `ant auth login`) | platform.claude.com |
| ChatGPT | `OPENAI_API_KEY` | platform.openai.com |
| Gemini | `GEMINI_API_KEY` | aistudio.google.com |
| Grok | `XAI_API_KEY` | console.x.ai |
| Muse | `META_API_KEY` | dev.meta.ai (public preview, US) |

On Windows (PowerShell), set a key like this, then open a new terminal:

```bash
setx OPENAI_API_KEY "sk-..."
```

Each AI bills to its own account. Each provider only ever gets its own key.

Then check that the keys work and the model names exist:

```bash
python run.py check
```

Model names change often. If one shows NOT FOUND, list the ones your key can use and put the
right one in `team.toml`:

```bash
python run.py models gemini
```

## Use it

```bash
python run.py task C:/code/my-app "Add a --dry-run flag to the CLI, with tests"
```

You watch every hand-off live, color-coded per agent, approve commands, and after the Lead's
answer you can keep talking to it. Leave out the task to start by chatting. Transcripts go to
`runs/<time>/` (`log.jsonl` with everything, `summary.md` with the final answer).

## Tests

These run offline, with no keys, network or cost. Fake versions of each provider's API test
the adapters, and a scripted team run tests delegation, the roundtable, file edits, commands
and the folder boundary.

```bash
python -m pytest tests -q
```

## How it's built

- `team.toml`: seats, providers and settings.
- `mixteam/models.py`: one adapter per API style. These are Anthropic Messages (Claude),
  OpenAI Responses (ChatGPT, Grok, Muse), and OpenAI Chat Completions (Gemini's
  OpenAI-compatible endpoint). Each keeps its conversation in its provider's own format.
- `mixteam/tools.py`: the shared tools and the folder boundary.
- `mixteam/team.py`: the Lead, delegation, the roundtable, parallel work, approvals and logs.
- `run.py`: the command line.
