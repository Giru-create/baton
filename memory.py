"""Memory storage utilities for Baton (standard library only)."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Optional

BATON_DIR_NAME = ".baton"
HISTORY_DIR_NAME = "history"
STATE_FILE_NAME = "state.json"
AGENTS_FILE_NAME = "AGENTS.md"
DEFAULT_GOAL = "No goal specified yet."
FAILURE_NOTE_PATTERN = re.compile(r"\b(failed|tried|error)\b", re.IGNORECASE)
GIT_COMMAND_TIMEOUT_SECONDS = 5
WATCH_IGNORED_DIRS = frozenset(
    {".git", ".baton", "testenv", "__pycache__", "node_modules"}
)
WATCH_INTERVAL_SECONDS = 5
WATCH_HISTORY_COOLDOWN_SECONDS = 60
MAX_HISTORY_BACKUPS = 20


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
    cleaned_goal, _ = redact_secrets(goal.strip())
    normalized_goal = cleaned_goal or DEFAULT_GOAL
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


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write JSON to `path` atomically via a temporary file in the same directory."""
    payload = json.dumps(data, indent=2) + "\n"
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".state_",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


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
    _atomic_write_json(state_path, state)
    return True, state_path


POST_COMMIT_COMMAND = (
    "baton save --from-git --quiet >/dev/null 2>&1 "
    "|| python -m baton save --from-git --quiet >/dev/null 2>&1 "
    "|| true"
)


def install_post_commit_hook(
    base_dir: Optional[Path] = None,
) -> tuple[Optional[Path], bool]:
    """Install or append the Baton post-commit hook if `base_dir` is a Git repo.

    Returns `(hook_path, modified)`. `hook_path` is None if `.git` is not present.
    """
    root = _resolve_base_dir(base_dir)
    git_dir = root / ".git"
    if not git_dir.is_dir():
        return None, False

    hooks_dir = git_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "post-commit"

    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8", errors="replace")
        if "baton save --from-git --quiet" in existing:
            return hook_path, False
        normalized = existing.replace("\r\n", "\n")
        if normalized and not normalized.endswith("\n"):
            normalized += "\n"
        updated_content = f"{normalized}# Baton auto-save\n{POST_COMMIT_COMMAND}\n"
        hook_path.write_bytes(updated_content.encode("utf-8"))
        modified = True
    else:
        content = f"#!/bin/sh\n# Baton auto-save\n{POST_COMMIT_COMMAND}\n"
        hook_path.write_bytes(content.encode("utf-8"))
        modified = True

    try:
        hook_path.chmod(hook_path.stat().st_mode | 0o111)
    except OSError:
        pass

    return hook_path, modified


AGENTS_SECTION_TITLE = "## Baton Project Memory"
AGENTS_SECTION_BODY = (
    'After completing a task, or when an approach fails, run '
    '`baton save --note "<what happened and why>" --next-step "<what to do next>"`. '
    'At the start of a session, run `baton resume` and read the output.'
)
AGENTS_SECTION = f"{AGENTS_SECTION_TITLE}\n\n{AGENTS_SECTION_BODY}\n"


def ensure_agents_md(base_dir: Optional[Path] = None) -> tuple[Path, str]:
    """Create or append Baton instructions to `AGENTS.md`.

    Returns `(agents_path, action)` where `action` is `'created'`, `'updated'`,
    or `'unchanged'`.
    """
    root = _resolve_base_dir(base_dir)
    agents_path = root / AGENTS_FILE_NAME

    if agents_path.exists():
        existing = agents_path.read_text(encoding="utf-8", errors="replace")
        if AGENTS_SECTION_TITLE in existing or "baton save --note" in existing:
            return agents_path, "unchanged"
        separator = ""
        if existing:
            separator = "\n" if existing.endswith("\n") else "\n\n"
            if existing.endswith("\n") and not existing.endswith("\n\n"):
                separator = "\n"
        agents_path.write_text(f"{existing}{separator}{AGENTS_SECTION}", encoding="utf-8")
        return agents_path, "updated"

    agents_path.write_text(AGENTS_SECTION, encoding="utf-8")
    return agents_path, "created"


GITIGNORE_FILE_NAME = ".gitignore"
GITIGNORE_BATON_ENTRY = ".baton/"


def ensure_gitignore(base_dir: Optional[Path] = None) -> tuple[Path, bool]:
    """Ensure `.baton/` is present in `.gitignore` without duplicating it."""
    root = _resolve_base_dir(base_dir)
    gitignore_path = root / GITIGNORE_FILE_NAME

    if gitignore_path.exists():
        existing = gitignore_path.read_text(encoding="utf-8", errors="replace")
        entries = {line.strip() for line in existing.splitlines()}
        if GITIGNORE_BATON_ENTRY in entries or ".baton" in entries:
            return gitignore_path, False
        separator = "" if (not existing or existing.endswith("\n")) else "\n"
        gitignore_path.write_text(
            f"{existing}{separator}{GITIGNORE_BATON_ENTRY}\n", encoding="utf-8"
        )
        return gitignore_path, True

    gitignore_path.write_text(f"{GITIGNORE_BATON_ENTRY}\n", encoding="utf-8")
    return gitignore_path, True


SECRET_KEY_VALUE_PATTERN = re.compile(
    r'(\b(?:api[_-]?key|password|secret|token)\s*[=:]\s*)(?:"[^"]*"|\'[^\']*\'|[^\s,;]+)',
    re.IGNORECASE,
)
SECRET_PHRASE_PATTERN = re.compile(
    r'(\b(?:api[_-]?key|password|secret|token)\s+is\s+)(?:"[^"]*"|\'[^\']*\'|[^\s,;]+)',
    re.IGNORECASE,
)
SECRET_BEARER_PATTERN = re.compile(
    r"(\bBearer\s+)[A-Za-z0-9._~+/=-]+",
    re.IGNORECASE,
)
SECRET_PREFIX_PATTERN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]+|ghp_[A-Za-z0-9_-]+|github_pat_[A-Za-z0-9_]+|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"
)


def redact_secrets(text: str) -> tuple[str, bool]:
    """Replace key/password/token values in `text` with `[REDACTED]`."""
    redacted, count_kv = SECRET_KEY_VALUE_PATTERN.subn(r"\1[REDACTED]", text)
    redacted, count_phrase = SECRET_PHRASE_PATTERN.subn(r"\1[REDACTED]", redacted)
    redacted, count_bearer = SECRET_BEARER_PATTERN.subn(r"\1[REDACTED]", redacted)
    redacted, count_prefix = SECRET_PREFIX_PATTERN.subn("[REDACTED]", redacted)
    return redacted, (count_kv + count_phrase + count_bearer + count_prefix) > 0


def scan_project_files(base_dir: Optional[Path] = None) -> dict[str, int]:
    """Return a mapping of relative POSIX file paths to `st_mtime_ns`, ignoring excluded dirs."""
    root = _resolve_base_dir(base_dir)
    snapshot: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in WATCH_IGNORED_DIRS]
        current_dir = Path(dirpath)
        for filename in filenames:
            file_path = current_dir / filename
            try:
                mtime_ns = file_path.stat().st_mtime_ns
            except OSError:
                continue
            snapshot[file_path.relative_to(root).as_posix()] = mtime_ns
    return snapshot


def detect_changed_files(
    previous: dict[str, int], current: dict[str, int]
) -> list[str]:
    """Return sorted relative paths of files added or modified since `previous`."""
    return sorted(
        path
        for path, mtime_ns in current.items()
        if path not in previous or previous[path] != mtime_ns
    )


def record_watched_changes(
    changed_files: list[str],
    create_history: bool,
    base_dir: Optional[Path] = None,
) -> tuple[Path, Optional[Path]]:
    """Save `recently_changed_files` to `state.json`, optionally archiving history."""
    root = _resolve_base_dir(base_dir)
    state_path = get_state_path(root)
    state = load_memory(root)

    snapshot_path: Optional[Path] = None
    if create_history:
        snapshot_path = _archive_state(state_path, root)

    state["recently_changed_files"] = changed_files
    state["updated_at"] = utc_now_iso()
    _atomic_write_json(state_path, state)
    return state_path, snapshot_path


def _history_snapshot_path(history_dir: Path) -> Path:
    """Return a unique timestamped path inside `.baton/history`."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    candidate = history_dir / f"state_{stamp}.json"
    counter = 1
    while candidate.exists():
        candidate = history_dir / f"state_{stamp}_{counter}.json"
        counter += 1
    return candidate


def _prune_history(
    history_dir: Path, max_backups: int = MAX_HISTORY_BACKUPS
) -> None:
    """Keep only the newest `max_backups` `state_*.json` files in `.baton/history/`."""
    backups = [p for p in history_dir.glob("state_*.json") if p.is_file()]
    if len(backups) <= max_backups:
        return
    backups.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    for old_backup in backups[max_backups:]:
        old_backup.unlink(missing_ok=True)


def _archive_state(state_path: Path, root: Path) -> Path:
    """Copy `state_path` into `.baton/history/` and prune older backups."""
    history_dir = get_baton_dir(root) / HISTORY_DIR_NAME
    history_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = _history_snapshot_path(history_dir)
    shutil.copy2(state_path, snapshot_path)
    _prune_history(history_dir)
    return snapshot_path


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
            f"State file not found at '{state_path}'. Run 'baton init' first."
        )
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"State file '{state_path}' contains invalid JSON."
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(
            f"State file '{state_path}' must contain a JSON object."
        )
    for list_key in ("decisions", "failed_attempts"):
        if not isinstance(data.get(list_key), list):
            data[list_key] = []
    return data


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
    if diff_res.returncode == 0:
        changed_files = [
            line.strip() for line in diff_res.stdout.splitlines() if line.strip()
        ]
    else:
        show_res = _run_git_command(["show", "--name-only", "--pretty=", "HEAD"], base_dir)
        changed_files = (
            [line.strip() for line in show_res.stdout.splitlines() if line.strip()]
            if show_res.returncode == 0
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

    snapshot_path = _archive_state(state_path, root)

    warnings: list[str] = []
    any_redacted = False

    if goal is not None and goal.strip():
        cleaned_goal, was_redacted = redact_secrets(goal.strip())
        any_redacted = any_redacted or was_redacted
        state["goal"] = cleaned_goal
    if status is not None and status.strip():
        cleaned_status, was_redacted = redact_secrets(status.strip())
        any_redacted = any_redacted or was_redacted
        state["status"] = cleaned_status
    if next_step is not None and next_step.strip():
        cleaned_next_step, was_redacted = redact_secrets(next_step.strip())
        any_redacted = any_redacted or was_redacted
        state["next_step"] = cleaned_next_step
    if note is not None and note.strip():
        cleaned_note, was_redacted = redact_secrets(note.strip())
        any_redacted = any_redacted or was_redacted
        target_key = _classify_note(cleaned_note)
        if not isinstance(state.get(target_key), list):
            state[target_key] = []
        state[target_key].append(cleaned_note)

    if any_redacted:
        warnings.append(
            "Warning: Possible secret detected; value replaced with [REDACTED]."
        )

    if from_git:
        git_data, git_warning = collect_git_context(root)
        if git_warning:
            warnings.append(git_warning)
        if git_data is not None:
            state["git"] = git_data

    state["updated_at"] = utc_now_iso()
    _atomic_write_json(state_path, state)
    warning = "\n".join(warnings) if warnings else None
    return state_path, snapshot_path, warning
