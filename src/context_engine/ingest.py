"""The single funnel every collector feeds into.

``add_entry`` is the one place that decides whether an observation is worth
keeping, scrubs anything secret-looking, and then either reinforces a
near-duplicate or embeds-and-inserts a fresh row. Keeping this logic in one
place means all collectors get redaction, dedupe, and decay-readiness for free.
"""

from __future__ import annotations

import re
import sys

from .config import CONFIG
from .embeddings import EmbeddingError, embed
from .retrieval import find_duplicate
from .store import Entry, connect, insert_entry, reinforce_entry

# --- secret hygiene ---------------------------------------------------------
# Patterns we never want to persist. This is best-effort, not a vault: the goal
# is to avoid casually capturing tokens that scroll past in a terminal.
_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(?:export\s+)?[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD)\s*=\s*\S+"),
    re.compile(r"\b(?:sk|pk|ghp|gho|ghs|xox[baprs])-[A-Za-z0-9_\-]{12,}\b"),  # common token prefixes
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                                      # AWS access key id
    re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),    # JWT
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{12,}"),
]

# Commands too low-signal to bother storing.
_TERMINAL_NOISE = re.compile(r"^\s*(ls|cd|pwd|clear|exit|ll|la|c|q|cat|echo)\b")


def looks_secret(text: str) -> bool:
    return any(p.search(text) for p in _SECRET_PATTERNS)


def normalize(text: str) -> str:
    """Collapse whitespace and trim. Returns '' if nothing useful remains."""
    return re.sub(r"\s+", " ", (text or "")).strip()


def should_store(text: str, source: str) -> bool:
    if len(text) < CONFIG.min_chars:
        return False
    if looks_secret(text):
        return False
    if source == "terminal" and _TERMINAL_NOISE.match(text):
        return False
    return True


def add_entry(
    content: str,
    source: str,
    *,
    topic_tags: list[str] | None = None,
    explicit: bool = False,
) -> Entry | None:
    """Normalize, filter, then reinforce-or-insert. Returns the affected Entry.

    Returns ``None`` if the text was filtered out (too short / secret / noise).
    Raises :class:`EmbeddingError` if Ollama is unavailable — collectors on a
    blocking path (e.g. the Claude hook) should catch and swallow this.
    """
    text = normalize(content)
    if not should_store(text, source):
        return None

    vec = embed(text)
    conn = connect()
    try:
        dup = find_duplicate(conn, vec)
        if dup is not None:
            # An explicit re-statement upgrades an incidental entry to explicit.
            reinforce_entry(conn, dup.id)
            if explicit and not dup.explicit:
                conn.execute("UPDATE entries SET explicit = 1 WHERE id = ?", (dup.id,))
                conn.commit()
            return dup
        new_id = insert_entry(
            conn,
            content=text,
            source=source,
            embedding=vec,
            topic_tags=topic_tags,
            explicit=explicit,
        )
        row = conn.execute("SELECT * FROM entries WHERE id = ?", (new_id,)).fetchone()
        return Entry.from_row(row)
    finally:
        conn.close()


def cli_main() -> int:
    """Entry point for the terminal collector.

    Reads a single observation from argv or stdin and ingests it as ``terminal``
    source. Always exits 0 so it can never break a user's shell prompt.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Ingest one observation.")
    parser.add_argument("text", nargs="*", help="Text to ingest (else read stdin).")
    parser.add_argument("--source", default="terminal", help="Collector source name.")
    parser.add_argument("--explicit", action="store_true", help="Mark as a deliberate fact.")
    args = parser.parse_args()

    text = " ".join(args.text) if args.text else sys.stdin.read()
    try:
        add_entry(text, args.source, explicit=args.explicit)
    except EmbeddingError:
        # Ollama down — never surface an error to the shell.
        pass
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(cli_main())
