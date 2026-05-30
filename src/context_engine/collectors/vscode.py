"""VS Code collector — ingests the JSONL the VS Code extension appends to.

The extension writes one JSON event per line (file opens/saves, workspace). This
module reads any *new* lines since the last run (tracking a byte offset in the
``meta`` table) and turns them into context entries. Run it periodically (cron)
or on demand.

Why a JSONL handoff instead of the extension writing SQLite directly: only one
process (the Python side) ever writes the DB, so there's no lock contention and
no need to ship a SQLite driver into the extension.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..config import CONFIG
from ..ingest import add_entry
from ..store import connect

_OFFSET_KEY = "vscode_jsonl_offset"


def _get_offset(conn) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (_OFFSET_KEY,)).fetchone()
    return int(row["value"]) if row else 0


def _set_offset(conn, offset: int) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (_OFFSET_KEY, str(offset)),
    )
    conn.commit()


def _event_to_text(ev: dict) -> str | None:
    kind = ev.get("kind")
    if kind == "workspace":
        ws = ev.get("workspace", "")
        name = Path(ws).name if ws else ""
        return f"Working in VS Code project: {name} ({ws})" if ws else None
    if kind in ("open", "save"):
        file = ev.get("file", "")
        if not file:
            return None
        lang = ev.get("language", "")
        verb = "Editing" if kind == "save" else "Opened"
        rel = Path(file)
        proj = rel.parent.name
        lang_part = f" [{lang}]" if lang else ""
        return f"{verb} {rel.name} in {proj}{lang_part}"
    return None


def run() -> int:
    """Ingest new VS Code events. Returns the number of entries added/reinforced."""
    path = CONFIG.vscode_jsonl
    if not path.exists():
        return 0

    conn = connect()
    try:
        offset = _get_offset(conn)
        size = path.stat().st_size
        if offset > size:
            offset = 0  # file was rotated/truncated; start over

        added = 0
        with path.open("r", encoding="utf-8") as fh:
            fh.seek(offset)
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = _event_to_text(ev)
                if not text:
                    continue
                try:
                    if add_entry(text, source="vscode") is not None:
                        added += 1
                except Exception:
                    continue
            new_offset = fh.tell()
        _set_offset(conn, new_offset)
        return added
    finally:
        conn.close()


def main() -> int:
    added = run()
    print(f"context-engine: ingested {added} VS Code event(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
