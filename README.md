# Baton

**Pass the work, not the explanation.**

Baton is a lightweight, local command-line tool that helps you save your project's current state—goal, status, decisions, failed attempts, next step, and optional Git context—so you can hand off work cleanly to your next AI coding session or come back days later without re-explaining everything.

- **Python standard library only** — zero third-party packages
- **No API key required**
- **Runs 100% locally** in your project folder

## Quick Start

```powershell
pip install git+https://github.com/Giru-create/baton.git
baton init
baton resume
```

---

## The Problem

When you switch between AI coding agents, start a fresh chat, or pause work for a few days, you lose momentum. You end up re-explaining:

- What you are trying to build
- What is already working
- Which approaches failed (so the next agent doesn't repeat them)
- What the immediate next step is

Baton stores that context in a simple local JSON file and turns it into a clean Markdown summary you can paste into any AI agent.

---

## Requirements

- **Python 3.10+** (uses only built-in standard library modules: `argparse`, `datetime`, `json`, `os`, `pathlib`, `re`, `shutil`, `subprocess`, `tempfile`, `time`, `typing`)
- **Optional:** Git (only needed if you use `--from-git` or the `post-commit` hook)

No third-party runtime dependencies or API keys are needed.

---

## Installation

Install Baton with `pip` so you can run `baton` directly from any folder:

```powershell
pip install git+https://github.com/Giru-create/baton.git
```

Verify it is installed:

```powershell
baton --help
```

Or run it as a Python module from the repository without installing:

```powershell
python -m baton --help
```

---

## Commands

### 1. `init` — Initialize Baton memory

Creates a `.baton` folder, a `.baton\history` subfolder, and `.baton\state.json` in the current working directory.

```powershell
baton init --goal "Fix the signup flow"
```

- `--goal` *(optional)*: Sets the initial project goal. If omitted or empty, Baton defaults to `"No goal specified yet."`.
- Default `status` is `"Just started"`.
- Default `next_step` is `"Ask the AI agent to inspect the project and propose the first step."`.
- **Project setup:**
  - If the folder is a Git repository, Baton installs (or appends to) `.git/hooks/post-commit` so commits automatically run `baton save --from-git --quiet` (falling back to `python -m baton save --from-git --quiet`) without ever blocking a commit.
  - Creates or appends Baton instructions to `AGENTS.md`.
  - Adds `.baton/` to `.gitignore` (creating `.gitignore` if missing) so local memory is not pushed to GitHub.
- **Safe re-runs:** If `.baton\state.json` already exists, `init` preserves it and still ensures the hook, `AGENTS.md`, and `.gitignore` entry exist without duplicates.

### 2. `save` — Record progress and decisions

Updates `.baton\state.json` with your latest progress, refreshes `updated_at`, and archives the previous state first.

```powershell
baton save --status "Login works, signup broken" --note "Switched token validation to JWT" --next-step "Add unit tests"
```

Supported flags (all optional):

- `--note`: Appends a note to your memory.
  - If the note contains words like `failed`, `tried`, or `error` (case-insensitive), Baton adds it to `failed_attempts`.
  - Otherwise, Baton adds it to `decisions`.
  - Don't put passwords or API keys in notes.
- `--goal`: Updates the project goal.
- `--status`: Updates the current status.
- `--next-step`: Updates the next step.
- `--from-git`: Captures Git context (`latest_commit`, `changed_files` from `HEAD~1` to `HEAD` or `HEAD` on an initial commit, and `status_files` from `git status --porcelain`).
- `--quiet`: Suppresses normal output and exits with code `0` (used by the Git `post-commit` hook).

**Secret redaction:** Before saving `--goal`, `--status`, `--next-step`, or `--note`, Baton scans for common secret patterns (`api_key`, `password`, `secret`, `token`, `Bearer` tokens, JWTs, `sk-...`, `ghp_...`, `github_pat_...`, `AKIA...`), replaces detected values with `[REDACTED]`, and prints a warning.

Example recording a failed attempt with Git context:

```powershell
baton save --note "Tried session cookies but failed due to CORS error" --from-git
```

### 3. `resume` — Print a Markdown handoff summary

Reads `.baton\state.json` and prints a formatted Markdown summary ready to paste into your next AI agent session.

```powershell
baton resume
```

If `.baton\state.json` does not exist yet, Baton prints a helpful message telling you to run `baton init` first.

### 4. `watch` — Watch for modified files

Polls the project every 5 seconds for added or modified files (ignoring `.git`, `.baton`, `testenv`, `__pycache__`, and `node_modules`) and saves `recently_changed_files` to `.baton\state.json`.

```powershell
baton watch
```

- Archives a history snapshot at most once per minute while watching.
- Press `Ctrl+C` to stop cleanly.

---

## Where Data Is Stored

All data stays inside a `.baton` folder in your current working directory:

```text
.baton/
├── state.json        # Current project memory
└── history/          # Timestamped backups of previous state.json files
```

`state.json` stores:
`project`, `created_at`, `updated_at`, `goal`, `status`, `decisions`, `failed_attempts`, `next_step`, and `git` (plus `recently_changed_files` when using `baton watch`).

---

## How History Works

Before `save` overwrites `.baton\state.json`, Baton copies the existing `state.json` into `.baton\history\` with a UTC timestamped filename (for example, `state_20261214T030830092779Z.json`). Baton keeps the newest 20 backups in `.baton\history\` and automatically deletes older ones.

---

## Git Fallback

When you pass `--from-git`, Baton runs Git commands using `subprocess` with a 5-second timeout:

- `git log -1 --pretty=%s` for the latest commit message
- `git diff --name-only HEAD~1 HEAD` (falling back to `git show --name-only --pretty= HEAD` on an initial commit) for recently changed files
- `git status --porcelain` for uncommitted/untracked files

If Git is not installed, a command times out, or the current folder is not a Git repository, Baton prints a friendly warning and still saves all your other memory fields without crashing:

```text
Baton: Warning: Current directory is not a Git repository; skipping Git context.
Baton: saved state to C:\path\to\project\.baton\state.json (archived previous state to C:\path\to\project\.baton\history\state_20261214T031055974446Z.json).
```

---

## Demo

Here is a complete workflow in PowerShell:

```powershell
# 1. Start tracking a task
baton init --goal "Fix the signup flow"

# 2. Save a decision and update status
baton save --status "Login works, signup broken" --note "Switched token validation to JWT" --next-step "Add unit tests"

# 3. Record a failed attempt so the next session doesn't repeat it
baton save --note "Tried session cookies but failed due to CORS error"

# 4. Generate a handoff summary
baton resume
```

Output of `baton resume`:

```markdown
# Baton Project Memory

## Project
baton

## Last updated
2026-12-14T03:08:30.206165+00:00

## Goal
Fix the signup flow

## Current status
Login works, signup broken

## Decisions
- Switched token validation to JWT

## Failed attempts
- Tried session cookies but failed due to CORS error

## Next step
Add unit tests

Paste this summary into your next AI agent to continue with full context.
```
