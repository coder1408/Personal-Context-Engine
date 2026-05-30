"""MCP server exposing the personal context store to any MCP-capable AI tool.

Tools:
- get_user_context(topic, k)  -> relevance-ranked, decay-weighted context
- add_fact(content)           -> store a deliberate, slow-to-decay fact
- list_recent(limit)          -> transparency: see what's actually stored

Run over stdio (the transport Claude Code / Cursor use). Register with:
    claude mcp add context-engine -- <path-to-con_eng-python> -m context_engine.mcp_server
"""

from __future__ import annotations

import datetime as _dt

from mcp.server.fastmcp import FastMCP

from .embeddings import EmbeddingError
from .ingest import add_entry
from .retrieval import get_relevant
from .store import connect, count, recent_entries

mcp = FastMCP("context-engine")


def _fmt_age(ts: float, now: float) -> str:
    days = (now - ts) / 86400.0
    if days < 1:
        return "today"
    if days < 2:
        return "yesterday"
    if days < 30:
        return f"{int(days)}d ago"
    return f"{int(days / 30)}mo ago"


@mcp.tool()
def get_user_context(topic: str, k: int = 8) -> str:
    """Retrieve what's known about the user that is relevant to `topic`.

    Call this BEFORE answering so you start with the user's real context instead
    of a blank slate. Returns only entries semantically related to `topic`;
    unrelated or stale context is filtered out, so it will not pull in things
    that don't apply to the current question.

    Args:
        topic: The subject of the user's current request (e.g. "deploying a
            FastAPI service", "their CSS preferences").
        k: Max number of context items to return.
    """
    try:
        conn = connect()
    except Exception as exc:  # pragma: no cover - defensive
        return f"(context-engine: store unavailable: {exc})"
    try:
        try:
            results = get_relevant(conn, topic, k=k)
        except EmbeddingError as exc:
            return f"(context-engine: embeddings unavailable: {exc})"
        if not results:
            return f"(no stored context relevant to: {topic})"
        now = _dt.datetime.now().timestamp()
        lines = [f"Relevant context about the user for '{topic}':"]
        for s in results:
            e = s.entry
            flags = []
            if e.explicit:
                flags.append("stated")
            if e.frequency > 1:
                flags.append(f"seen {e.frequency}x")
            meta = f"[{e.source}, {_fmt_age(e.last_seen_at, now)}"
            meta += (", " + ", ".join(flags)) if flags else ""
            meta += "]"
            lines.append(f"- {e.content} {meta}")
        return "\n".join(lines)
    finally:
        conn.close()


@mcp.tool()
def add_fact(content: str) -> str:
    """Store a deliberate fact about the user (preferences, stack, context).

    Use this when the user states something durable about themselves or how they
    work and want it remembered. Stored as an explicit fact, which decays much
    more slowly than passively-observed activity.

    Args:
        content: The fact to remember, as a self-contained sentence.
    """
    try:
        entry = add_entry(content, source="manual", explicit=True)
    except EmbeddingError as exc:
        return f"(context-engine: embeddings unavailable: {exc})"
    if entry is None:
        return "(not stored: too short, looked like a secret, or was noise)"
    return f"Stored fact (id={entry.id}): {entry.content}"


@mcp.tool()
def list_recent(limit: int = 15) -> str:
    """List the most recently seen context entries, for transparency/debugging.

    Lets the user (or you, on their behalf) see exactly what the context engine
    has captured. Args: limit — how many recent entries to show.
    """
    try:
        conn = connect()
    except Exception as exc:  # pragma: no cover - defensive
        return f"(context-engine: store unavailable: {exc})"
    try:
        total = count(conn)
        entries = recent_entries(conn, limit=limit)
        if not entries:
            return "(context store is empty)"
        now = _dt.datetime.now().timestamp()
        lines = [f"{total} total entries. Most recent {len(entries)}:"]
        for e in entries:
            tag = "fact" if e.explicit else e.source
            lines.append(f"- [{tag}, {_fmt_age(e.last_seen_at, now)}] {e.content}")
        return "\n".join(lines)
    finally:
        conn.close()


def main() -> None:
    """Console-script entry point: run the server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
