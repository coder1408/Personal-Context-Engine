"""The context store: SQLite schema, inserts, reinforcement, and decay.

This module owns the database. It deliberately knows nothing about *how* text is
embedded or retrieved — it just persists entries and their vectors, and applies
weight decay. The scoring/ranking logic lives in :mod:`retrieval`.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass

from .config import CONFIG
from .embeddings import from_blob, to_blob

VALID_SOURCES = {"claude", "terminal", "vscode", "chatgpt", "manual"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id           INTEGER PRIMARY KEY,
    content      TEXT    NOT NULL,
    source       TEXT    NOT NULL,
    topic_tags   TEXT,                       -- JSON array of strings
    created_at   REAL    NOT NULL,           -- epoch seconds, first seen
    last_seen_at REAL    NOT NULL,           -- epoch seconds, last reinforced
    frequency    INTEGER NOT NULL DEFAULT 1, -- how many times reinforced
    explicit     INTEGER NOT NULL DEFAULT 0, -- 1 = deliberately stated fact
    weight       REAL    NOT NULL DEFAULT 1.0,
    embedding    BLOB    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entries_source  ON entries(source);
CREATE INDEX IF NOT EXISTS idx_entries_created ON entries(created_at);
CREATE INDEX IF NOT EXISTS idx_entries_weight  ON entries(weight);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


@dataclass
class Entry:
    id: int
    content: str
    source: str
    topic_tags: list[str]
    created_at: float
    last_seen_at: float
    frequency: int
    explicit: bool
    weight: float
    embedding: list[float]

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Entry":
        return cls(
            id=row["id"],
            content=row["content"],
            source=row["source"],
            topic_tags=json.loads(row["topic_tags"]) if row["topic_tags"] else [],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            frequency=row["frequency"],
            explicit=bool(row["explicit"]),
            weight=row["weight"],
            embedding=from_blob(row["embedding"]),
        )


def connect() -> sqlite3.Connection:
    """Open the database, creating the schema and parent dir if needed."""
    CONFIG.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CONFIG.db_path))
    conn.row_factory = sqlite3.Row
    # WAL lets the (single) writer and any readers coexist without long locks.
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(_SCHEMA)
    return conn


def insert_entry(
    conn: sqlite3.Connection,
    *,
    content: str,
    source: str,
    embedding: list[float],
    topic_tags: list[str] | None = None,
    explicit: bool = False,
    now: float | None = None,
) -> int:
    """Insert a brand-new entry and return its id."""
    if source not in VALID_SOURCES:
        raise ValueError(f"Unknown source {source!r}; expected one of {VALID_SOURCES}")
    ts = now if now is not None else time.time()
    cur = conn.execute(
        """
        INSERT INTO entries
            (content, source, topic_tags, created_at, last_seen_at,
             frequency, explicit, weight, embedding)
        VALUES (?, ?, ?, ?, ?, 1, ?, 1.0, ?)
        """,
        (
            content,
            source,
            json.dumps(topic_tags or []),
            ts,
            ts,
            1 if explicit else 0,
            to_blob(embedding),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def reinforce_entry(
    conn: sqlite3.Connection,
    entry_id: int,
    *,
    weight_bump: float = 0.25,
    now: float | None = None,
) -> None:
    """A near-duplicate recurred: bump frequency, refresh recency, raise weight.

    Weight is capped so that something repeated constantly cannot dominate the
    store outright; it just stays reliably salient.
    """
    ts = now if now is not None else time.time()
    conn.execute(
        """
        UPDATE entries
           SET frequency    = frequency + 1,
               last_seen_at = ?,
               weight       = MIN(weight + ?, 5.0)
         WHERE id = ?
        """,
        (ts, weight_bump, entry_id),
    )
    conn.commit()


def all_entries(conn: sqlite3.Connection) -> list[Entry]:
    """Load every entry (fine at personal scale; swap for ANN if it grows large)."""
    rows = conn.execute("SELECT * FROM entries").fetchall()
    return [Entry.from_row(r) for r in rows]


def recent_entries(conn: sqlite3.Connection, limit: int = 20) -> list[Entry]:
    rows = conn.execute(
        "SELECT * FROM entries ORDER BY last_seen_at DESC LIMIT ?", (limit,)
    ).fetchall()
    return [Entry.from_row(r) for r in rows]


def apply_decay(conn: sqlite3.Connection) -> tuple[int, int]:
    """Multiply every weight by its decay rate, then prune stale rows.

    Explicit facts use the gentler ``explicit_decay_rate`` so deliberately-stored
    knowledge survives far longer than incidental observations.

    Returns ``(decayed_count, pruned_count)``.
    """
    conn.execute(
        "UPDATE entries SET weight = weight * ? WHERE explicit = 0",
        (CONFIG.decay_rate,),
    )
    conn.execute(
        "UPDATE entries SET weight = weight * ? WHERE explicit = 1",
        (CONFIG.explicit_decay_rate,),
    )
    decayed = conn.total_changes
    cur = conn.execute("DELETE FROM entries WHERE weight < ?", (CONFIG.prune_below,))
    pruned = cur.rowcount
    conn.commit()
    return decayed, pruned


def count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
