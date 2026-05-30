"""Relevance ranking.

Given a query, score every stored entry by combining three signals and drop
anything that isn't actually about the query. This is the layer that fixes the
"AI keeps citing the irrelevant PDF" problem: an entry only surfaces if it is
*semantically similar* to the query, regardless of how it was weighted.

    final_score = cosine_similarity  ×  weight  ×  recency_factor

- cosine_similarity gates relevance (hard threshold via min_similarity)
- weight encodes frequency / explicitness / how decayed the entry is
- recency_factor mildly favors recently-reinforced entries
"""

from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass

from .config import CONFIG
from .embeddings import embed
from .store import Entry, all_entries


@dataclass
class ScoredEntry:
    entry: Entry
    similarity: float
    score: float


def _cosine(a: list[float], b: list[float]) -> float:
    # Vectors are L2-normalized at embed time, so a dot product *is* cosine.
    # Guard against any length mismatch (e.g. model changed) by zipping.
    return sum(x * y for x, y in zip(a, b))


def _recency_factor(last_seen_at: float, now: float) -> float:
    """Exponential decay in [recency floor, 1.0] based on age since last seen."""
    age_days = max(0.0, (now - last_seen_at) / 86400.0)
    half_life = max(CONFIG.recency_half_life_days, 1e-6)
    decayed = 0.5 ** (age_days / half_life)  # 1.0 fresh -> 0 very old
    # Blend with 1.0 so recency nudges rather than dominates.
    s = CONFIG.recency_strength
    return (1.0 - s) + s * decayed


def get_relevant(
    conn: sqlite3.Connection,
    query: str,
    k: int | None = None,
    *,
    min_similarity: float | None = None,
    now: float | None = None,
) -> list[ScoredEntry]:
    """Return up to ``k`` entries relevant to ``query``, best first.

    Entries below ``min_similarity`` are excluded entirely.
    """
    k = k if k is not None else CONFIG.default_k
    threshold = min_similarity if min_similarity is not None else CONFIG.min_similarity
    now = now if now is not None else time.time()

    qvec = embed(query)
    scored: list[ScoredEntry] = []
    for e in all_entries(conn):
        sim = _cosine(qvec, e.embedding)
        if sim < threshold:
            continue
        rf = _recency_factor(e.last_seen_at, now)
        scored.append(ScoredEntry(entry=e, similarity=sim, score=sim * e.weight * rf))

    scored.sort(key=lambda s: s.score, reverse=True)
    return scored[:k]


def find_duplicate(
    conn: sqlite3.Connection,
    embedding: list[float],
    *,
    threshold: float | None = None,
) -> Entry | None:
    """Return the most similar existing entry if it's a near-duplicate, else None.

    Used by ingest to decide between reinforcing an existing entry and inserting
    a new one.
    """
    threshold = threshold if threshold is not None else CONFIG.dedupe_similarity
    best: Entry | None = None
    best_sim = -math.inf
    for e in all_entries(conn):
        sim = _cosine(embedding, e.embedding)
        if sim > best_sim:
            best_sim, best = sim, e
    if best is not None and best_sim >= threshold:
        return best
    return None
