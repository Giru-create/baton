"""Command-line interface for Baton."""

import argparse
import time
from typing import Callable, Optional, Sequence

from memory import (
    WATCH_HISTORY_COOLDOWN_SECONDS,
    WATCH_INTERVAL_SECONDS,
    detect_changed_files,
    ensure_agents_md,
    ensure_gitignore,
    init_memory,
    install_post_commit_hook,
    load_memory,
    record_watched_changes,
    redact_secrets,
    save_memory,
    scan_project_files,
)
from summary import create_summary

__version__ = "0.1.0"


def handle_init(args: argparse.Namespace) -> int:
    """Handle the `init` subcommand."""
    created, state_path = init_memory(goal=args.goal)
    if not created:
        print(
            f"Baton: '{state_path}' already exists. Existing memory was preserved."
        )
    else:
        if args.goal:
            _, goal_redacted = redact_secrets(args.goal)
            if goal_redacted:
                print(
                    "Baton: Warning: Possible secret detected; value replaced with [REDACTED]."
                )
        print(f"Baton: initialized memory at {state_path}")

    hook_path, hook_installed = install_post_commit_hook()
    if hook_path is not None and hook_installed:
        print(f"Baton: installed Git post-commit hook at {hook_path}")
    agents_path, agents_action = ensure_agents_md()
    if agents_action in {"created", "updated"}:
        print(f"Baton: {agents_action} {agents_path}")
    gitignore_path, gitignore_updated = ensure_gitignore()
    if gitignore_updated:
        print(f"Baton: added '.baton/' to {gitignore_path}")
    return 0


def handle_save(args: argparse.Namespace) -> int:
    """Handle the `save` subcommand."""
    try:
        state_path, snapshot_path, warning = save_memory(
            note=args.note,
            goal=args.goal,
            status=args.status,
            next_step=args.next_step,
            from_git=args.from_git,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        if args.quiet:
            return 0
        print(f"Baton: {exc}")
        return 1

    if not args.quiet:
        if warning:
            for line in warning.splitlines():
                print(f"Baton: {line}")
        print(
            f"Baton: saved state to {state_path} (archived previous state to {snapshot_path})."
        )
    return 0


def handle_resume(_args: argparse.Namespace) -> int:
    """Handle the `resume` subcommand."""
    try:
        state = load_memory()
    except FileNotFoundError:
        print("Baton: no state.json found. Run 'baton init' first.")
        return 1
    except (ValueError, OSError) as exc:
        print(f"Baton: {exc}")
        return 1

    print(create_summary(state))
    return 0


def handle_watch(_args: argparse.Namespace) -> int:
    """Handle the `watch` subcommand."""
    try:
        load_memory()
    except FileNotFoundError:
        print("Baton: no state.json found. Run 'baton init' first.")
        return 1
    except (ValueError, OSError) as exc:
        print(f"Baton: {exc}")
        return 1

    print(
        f"Baton: watching for file changes every {WATCH_INTERVAL_SECONDS}s "
        "(press Ctrl+C to stop)..."
    )
    previous_snapshot = scan_project_files()
    last_history_at: Optional[float] = None

    try:
        while True:
            time.sleep(WATCH_INTERVAL_SECONDS)
            try:
                current_snapshot = scan_project_files()
                changed_files = detect_changed_files(
                    previous_snapshot, current_snapshot
                )
                previous_snapshot = current_snapshot

                if not changed_files:
                    continue

                now_mono = time.monotonic()
                should_archive = (
                    last_history_at is None
                    or (now_mono - last_history_at) >= WATCH_HISTORY_COOLDOWN_SECONDS
                )
                _, snapshot_path = record_watched_changes(
                    changed_files, create_history=should_archive
                )
                if snapshot_path is not None:
                    last_history_at = now_mono

                print(
                    f"Baton: recorded {len(changed_files)} changed file(s): "
                    + ", ".join(changed_files)
                )
            except (OSError, PermissionError):
                continue
    except KeyboardInterrupt:
        print("\nBaton: stopped watching.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    """Build and return the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="baton",
        description="Baton CLI for managing and resuming work context.",
    )
    subparsers = parser.add_subparsers(
        dest="command",
        title="commands",
        required=True,
    )

    commands: dict[str, tuple[str, Callable[[argparse.Namespace], int]]] = {
        "init": ("Initialize Baton in the current workspace.", handle_init),
        "save": ("Save the current session state.", handle_save),
        "resume": ("Resume from a previously saved state.", handle_resume),
        "watch": ("Watch for modified files and update state.json.", handle_watch),
    }

    subparsers_map: dict[str, argparse.ArgumentParser] = {}
    for name, (help_text, handler) in commands.items():
        subparser = subparsers.add_parser(name, help=help_text)
        subparser.set_defaults(func=handler)
        subparsers_map[name] = subparser

    subparsers_map["init"].add_argument(
        "--goal",
        default="",
        help="Initial goal for the project.",
    )
    subparsers_map["save"].add_argument(
        "--note",
        default=None,
        help="Note to record in decisions or failed_attempts.",
    )
    subparsers_map["save"].add_argument(
        "--goal",
        default=None,
        help="Updated goal for the project.",
    )
    subparsers_map["save"].add_argument(
        "--status",
        default=None,
        help="Updated status for the project.",
    )
    subparsers_map["save"].add_argument(
        "--next-step",
        default=None,
        help="Next step to record.",
    )
    subparsers_map["save"].add_argument(
        "--from-git",
        action="store_true",
        help="Capture latest commit, changed files, and status from Git.",
    )
    subparsers_map["save"].add_argument(
        "--quiet",
        action="store_true",
        help="Suppress normal output.",
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse CLI arguments and dispatch to the selected command."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
