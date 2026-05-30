"""Claude Code hook collector.

Registered as a command hook in ~/.claude/settings.json (appended alongside any
existing hooks). Claude Code pipes the event as JSON on stdin. We pull the
high-signal text out of it and ingest it.

Hard rule: this runs *inside* Claude's request path, so it must exit 0 fast and
never raise, no matter what — a slow or crashing hook degrades the user's
session. Every failure path is swallowed.
"""

from __future__ import annotations

import json
import sys

# Most event types carry little durable signal; these are the ones worth keeping.
_INTERESTING_EVENTS = {"UserPromptSubmit", "Stop", "SubagentStop"}


def _extract(event: dict) -> tuple[str, list[str]] | None:
    """Return (text, topic_tags) worth storing, or None to skip this event."""
    name = event.get("hook_event_name") or event.get("hookEventName") or ""
    if name not in _INTERESTING_EVENTS:
        return None

    # UserPromptSubmit: the prompt the user just typed — highest signal.
    prompt = event.get("prompt") or event.get("user_prompt")
    if isinstance(prompt, str) and prompt.strip():
        cwd = event.get("cwd", "")
        tags = ["claude-prompt"]
        if cwd:
            tags.append(f"cwd:{cwd}")
        return prompt, tags

    return None


def main() -> int:
    try:
        raw = sys.stdin.read()
        event = json.loads(raw)
    except Exception:
        return 0  # not JSON / no stdin — nothing to do

    try:
        extracted = _extract(event)
        if extracted is None:
            return 0
        text, tags = extracted
        # Import lazily so a broken store/Ollama never delays the common skip path.
        from ..ingest import add_entry

        add_entry(text, source="claude", topic_tags=tags)
    except Exception:
        # Never let anything propagate into Claude's session.
        return 0
    return 0


if __name__ == "__main__":
    # Always exit 0.
    try:
        main()
    finally:
        sys.exit(0)
