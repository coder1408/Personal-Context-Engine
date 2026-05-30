#!/usr/bin/env python3
"""Apply time decay to the context store. Run daily via cron.

Each run multiplies every entry's weight by its decay rate (gentler for explicit
facts), then prunes entries that have decayed below the floor. This is what makes
old, un-reinforced context fade instead of cluttering retrieval forever.

Suggested crontab entry (runs at 03:00 daily):
    0 3 * * * /home/ishan/miniconda3/envs/con_eng/bin/python \
        /home/ishan/Desktop/Ishan/Coding/Projects/context-engine/scripts/decay.py >> /tmp/context-engine-decay.log 2>&1
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# Allow running directly without an install: add src/ to the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from context_engine.store import apply_decay, connect, count  # noqa: E402


def main() -> int:
    conn = connect()
    try:
        before = count(conn)
        _, pruned = apply_decay(conn)
        after = count(conn)
    finally:
        conn.close()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] context-engine decay: {before} -> {after} entries (pruned {pruned}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
