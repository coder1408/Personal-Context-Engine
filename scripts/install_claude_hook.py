#!/usr/bin/env python3
"""Append the context-engine collector to ~/.claude/settings.json — safely.

This is *additive*: it backs up settings.json, then adds our hook command to the
relevant event arrays without touching any hooks already there (e.g. the existing
pixel-agents hooks). Idempotent — running it twice won't duplicate our entry.

Usage:
    python scripts/install_claude_hook.py            # install
    python scripts/install_claude_hook.py --uninstall
    python scripts/install_claude_hook.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SETTINGS = Path.home() / ".claude" / "settings.json"
# Events we want to capture. Keep this minimal — prompts carry the most signal.
HOOK_EVENTS = ["UserPromptSubmit"]


def hook_command(python: str, repo_root: Path) -> str:
    # Run our collector module with the project's interpreter. PYTHONPATH points
    # at src/ so it works even without an editable install present.
    src = repo_root / "src"
    return (
        f'PYTHONPATH="{src}" "{python}" -m context_engine.collectors.claude_hook'
    )


def is_our_hook(cmd: str) -> bool:
    return "context_engine.collectors.claude_hook" in cmd


def build_hook_entry(command: str) -> dict:
    return {
        "matcher": "",
        "hooks": [{"type": "command", "command": command, "timeout": 10}],
    }


def install(settings: dict, command: str) -> bool:
    """Add our hook to each event array if not already present. Returns changed?"""
    hooks = settings.setdefault("hooks", {})
    changed = False
    for event in HOOK_EVENTS:
        arr = hooks.setdefault(event, [])
        already = any(
            is_our_hook(h.get("command", ""))
            for entry in arr
            for h in entry.get("hooks", [])
        )
        if not already:
            arr.append(build_hook_entry(command))
            changed = True
    return changed


def uninstall(settings: dict) -> bool:
    """Remove only our hook entries, leaving everything else intact."""
    hooks = settings.get("hooks", {})
    changed = False
    for event, arr in list(hooks.items()):
        new_arr = []
        for entry in arr:
            inner = [h for h in entry.get("hooks", []) if not is_our_hook(h.get("command", ""))]
            if inner:
                entry["hooks"] = inner
                new_arr.append(entry)
            elif not entry.get("hooks"):
                # entry had only our hook -> drop the whole entry
                changed = True
            else:
                new_arr.append(entry)
        if len(new_arr) != len(arr):
            changed = True
        hooks[event] = new_arr
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Print result, don't write.")
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Interpreter to run the hook with (default: this one).",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]

    if not SETTINGS.exists():
        print(f"No settings file at {SETTINGS}; nothing to do.")
        return 1

    settings = json.loads(SETTINGS.read_text())

    if args.uninstall:
        changed = uninstall(settings)
        action = "Removed context-engine hook"
    else:
        command = hook_command(args.python, repo_root)
        changed = install(settings, command)
        action = "Added context-engine hook"
        print(f"Hook command:\n  {command}\n")

    if not changed:
        print("No change needed (already in the desired state).")
        return 0

    rendered = json.dumps(settings, indent=2)
    if args.dry_run:
        print("--- DRY RUN; would write: ---")
        print(rendered)
        return 0

    backup = SETTINGS.with_suffix(f".json.bak.{int(time.time())}")
    shutil.copy2(SETTINGS, backup)
    SETTINGS.write_text(rendered + "\n")
    print(f"{action}. Backup saved to {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
