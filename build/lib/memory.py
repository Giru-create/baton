"""Memory storage utilities for Baton (standard library only)."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Optional

BATON_DIR_NAME = ".baton"
HISTORY_DIR_NAME = "history"
STATE_FILE_NAME = "state.json"
DEFAULT_GOAL = "No goal specified yet."
FAILURE_NOTE_PATTERN = re.compile(r"\b(failed|tried|error)\b", re.IGNORECASE)
GIT_COMMAND_TIMEOUT_SECONDS = 5


def _resolve_base_dir(base_dir: Optional[Path] = None) -> Path:
    """Return the resolved target directory, defaulting to the current working directory."""
    return (base_dir if base_dir is not None else Path.cwd()).resolve()


def get_baton_dir(base_dir: Optional[Path] = None) -> Path:
    """Return the path to the `.baton` directory."""
    return _resolve_base_dir(base_dir) / BATON_DIR_NAME


def get_state_path(base_dir: Optional[Path] = None) -> Path:
    """Return the path to `.baton/state.json`."""
    return get_baton_dir(base_dir) / STATE_FILE_NAME


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def create_initial_state(project: str, goal: str = "") -> dict[str, Any]:
    """Create the initial Baton state dictionary."""
    now = utc_now_iso()
    normalized_goal = goal.strip() or DEFAULT_GOAL
    return {
        "project": project,
        "created_at": now,
        "updated_at": now,
        "goal": normalized_goal,
        "status": "Just started",
        "decisions": [],
        "failed_attempts": [],
        "next_step": "Ask the AI agent to inspect the project and propose the first step.",
        "git": {},
    }


def init_memory(goal: str = "", base_dir: Optional[Path] = None) -> tuple[bool, Path]:
    """Initialize `.baton/history` and `.baton/state.json` if not already present.

    Returns `(created, state_path)`, where `created` is False if `.baton/state.json`
    already existed.
    """
    root = _resolve_base_dir(base_dir)
    baton_dir = root / BATON_DIR_NAME
    history_dir = baton_dir / HISTORY_DIR_NAME
    state_path = baton_dir / STATE_FILE_NAME

    if state_path.exists():
        return False, state_path

    baton_dir.mkdir(parents=True, exist_ok=True)
    history_dir.mkdir(parents=True, exist_ok=True)
    state = create_initial_state(project=root.name, goal=goal)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return True, state_path


def _history_snapshot_path(history_dir: Path) -> Path:
    """Return a unique timestamped path inside `.baton/history`."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    candidate = history_dir / f"state_{stamp}.json"
    counter = 1
    while candidate.exists():
        candidate = history_dir / f"state_{stamp}_{counter}.json"
        counter += 1
    return candidate


def _classify_note(note: str) -> str:
    """Return the state list key (`failed_attempts` or `decisions`) for a note."""
    if FAILURE_NOTE_PATTERN.search(note):
        return "failed_attempts"
    return "decisions"


def load_memory(base_dir: Optional[Path] = None) -> dict[str, Any]:
    """Load saved Baton memory state from `.baton/state.json`."""
    state_path = get_state_path(base_dir)
    if not state_path.exists():
        raise FileNotFoundError(
            f"State file not found at '{state_path}'. Run 'python baton.py init' first."
        )
    return json.loads(state_path.read_text(encoding="utf-8"))


def _run_git_command(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a git subcommand with a timeout."""
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=GIT_COMMAND_TIMEOUT_SECONDS,
        check=False,
    )


def collect_git_context(
    base_dir: Path,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Collect Git commit, diff, and status information for `base_dir`.

    Returns `(git_data, warning)`. When Git is missing, times out, or `base_dir`
    is not a Git repository, returns `(None, friendly_warning)`.
    """
    try:
        probe = _run_git_command(["rev-parse", "--is-inside-work-tree"], base_dir)
    except FileNotFoundError:
        return None, "Warning: Git is not installed; skipping Git context."
    except subprocess.TimeoutExpired:
        return None, "Warning: Git command timed out; skipping Git context."

    if probe.returncode != 0 or probe.stdout.strip().lower() != "true":
        return (
            None,
            "Warning: Current directory is not a Git repository; skipping Git context.",
        )

    try:
        log_res = _run_git_command(["log", "-1", "--pretty=%s"], base_dir)
        diff_res = _run_git_command(["diff", "--name-only", "HEAD~1", "HEAD"], base_dir)
        status_res = _run_git_command(["status", "--porcelain"], base_dir)
    except subprocess.TimeoutExpired:
        return None, "Warning: Git command timed out; skipping Git context."

    latest_commit = log_res.stdout.strip() if log_res.returncode == 0 else ""
    changed_files = (
        [line.strip() for line in diff_res.stdout.splitlines() if line.strip()]
        if diff_res.returncode == 0
        else []
    )
    status_files = (
        [
            line[3:].strip() if len(line) > 3 else line.strip()
            for line in status_res.stdout.splitlines()
            if line.strip()
        ]
        if status_res.returncode == 0
        else []
    )

    return {
        "latest_commit": latest_commit,
        "changed_files": changed_files,
        "status_files": status_files,
    }, None


def save_memory(
    note: Optional[str] = None,
    goal: Optional[str] = None,
    status: Optional[str] = None,
    next_step: Optional[str] = None,
    from_git: bool = False,
    base_dir: Optional[Path] = None,
) -> tuple[Path, Path, Optional[str]]:
    """Archive current state to `.baton/history/` and save updated `.baton/state.json`."""
    root = _resolve_base_dir(base_dir)
    state_path = get_state_path(root)
    state = load_memory(root)

    history_dir = get_baton_dir(root) / HISTORY_DIR_NAME
    history_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = _history_snapshot_path(history_dir)
    shutil.copy2(state_path, snapshot_path)

    if goal is not None and goal.strip():
        state["goal"] = goal.strip()
    if status is not None and status.strip():
        state["status"] = status.strip()
    if next_step is not None and next_step.strip():
        state["next_step"] = next_step.strip()
    if note is not None and note.strip():
        cleaned_note = note.strip()
        target_key = _classify_note(cleaned_note)
        state.setdefault(target_key, []).append(cleaned_note)

    warning: Optional[str] = None
    if from_git:
        git_data, warning = collect_git_context(root)
        if git_data is not None:
            state["git"] = git_data

    state["updated_at"] = utc_now_iso()
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state_path, snapshot_path, warning
