"""Configuration loading.

Resolves settings from ``config.toml`` (preferred) or ``config.example.toml``
(fallback), and turns relative paths into absolute ones anchored at the repo root.
All other modules import :data:`CONFIG` rather than reading the file themselves.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

# repo root = three levels up from this file: src/context_engine/config.py -> repo/
REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve(path_str: str) -> Path:
    """Resolve a possibly-relative path against the repo root."""
    p = Path(path_str).expanduser()
    return p if p.is_absolute() else (REPO_ROOT / p)


def _load_raw() -> dict:
    for name in ("config.toml", "config.example.toml"):
        candidate = REPO_ROOT / name
        if candidate.exists():
            with candidate.open("rb") as fh:
                return tomllib.load(fh)
    raise FileNotFoundError(
        "No config.toml or config.example.toml found at repo root "
        f"({REPO_ROOT}). Copy config.example.toml to config.toml."
    )


@dataclass(frozen=True)
class Config:
    # storage
    db_path: Path
    vscode_jsonl: Path
    # embeddings
    ollama_url: str
    model: str
    dim: int
    # retrieval
    min_similarity: float
    default_k: int
    recency_strength: float
    recency_half_life_days: float
    # decay
    decay_rate: float
    explicit_decay_rate: float
    prune_below: float
    # ingest
    dedupe_similarity: float
    min_chars: int

    @classmethod
    def load(cls) -> "Config":
        raw = _load_raw()
        storage = raw.get("storage", {})
        emb = raw.get("embeddings", {})
        ret = raw.get("retrieval", {})
        dec = raw.get("decay", {})
        ing = raw.get("ingest", {})
        return cls(
            db_path=_resolve(storage.get("db_path", "data/context.db")),
            vscode_jsonl=_resolve(storage.get("vscode_jsonl", "data/vscode_events.jsonl")),
            ollama_url=emb.get("ollama_url", "http://localhost:11434").rstrip("/"),
            model=emb.get("model", "nomic-embed-text"),
            dim=int(emb.get("dim", 768)),
            min_similarity=float(ret.get("min_similarity", 0.45)),
            default_k=int(ret.get("default_k", 8)),
            recency_strength=float(ret.get("recency_strength", 0.15)),
            recency_half_life_days=float(ret.get("recency_half_life_days", 30.0)),
            decay_rate=float(dec.get("rate", 0.98)),
            explicit_decay_rate=float(dec.get("explicit_rate", 0.997)),
            prune_below=float(dec.get("prune_below", 0.05)),
            dedupe_similarity=float(ing.get("dedupe_similarity", 0.92)),
            min_chars=int(ing.get("min_chars", 12)),
        )


CONFIG = Config.load()
