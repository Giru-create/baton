"""Summary generation utilities for Baton (standard library only)."""

from typing import Any


def _format_list(items: Any, empty_text: str = "_None_") -> str:
    """Format a list of items as Markdown bullets."""
    if not items:
        return empty_text
    if isinstance(items, list):
        return "\n".join(f"- {item}" for item in items)
    return f"- {items}"


def _format_git_context(git_info: Any) -> str:
    """Format Git context dictionary or value as Markdown."""
    if isinstance(git_info, dict):
        lines: list[str] = []
        for key, value in git_info.items():
            if isinstance(value, list):
                joined = ", ".join(str(v) for v in value) if value else "_None_"
                lines.append(f"- **{key}**: {joined}")
            else:
                lines.append(f"- **{key}**: {value}")
        return "\n".join(lines)
    return str(git_info)


def create_summary(state: dict[str, Any]) -> str:
    """Generate a Markdown handoff summary from saved state."""
    project = state.get("project") or state.get("project_name") or "Unknown"
    updated_at = state.get("updated_at") or "Unknown"
    goal = state.get("goal") or "_None_"
    status = state.get("status") or "Unknown"
    decisions = _format_list(state.get("decisions"))
    failed_attempts = _format_list(state.get("failed_attempts"))
    next_step = state.get("next_step") or "_None_"

    sections = [
        "# Baton Project Memory",
        f"## Project\n{project}",
        f"## Last updated\n{updated_at}",
        f"## Goal\n{goal}",
        f"## Current status\n{status}",
        f"## Decisions\n{decisions}",
        f"## Failed attempts\n{failed_attempts}",
        f"## Next step\n{next_step}",
    ]

    git_info = state.get("git")
    if git_info:
        sections.append(f"## Git context\n{_format_git_context(git_info)}")

    sections.append(
        "Paste this summary into your next AI agent to continue with full context."
    )

    return "\n\n".join(sections)
