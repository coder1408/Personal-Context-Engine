"""Local embedding via Ollama.

Turns text into a float32 vector using a local model (``nomic-embed-text`` by
default). Nothing leaves the machine. Vectors are L2-normalized so that a plain
dot product equals cosine similarity downstream.
"""

from __future__ import annotations

import array
import logging

import httpx

from .config import CONFIG

# httpx logs every request at INFO; that's just noise for a localhost embed call.
logging.getLogger("httpx").setLevel(logging.WARNING)

# A single shared client keeps the (already cheap) localhost connection warm.
_client = httpx.Client(base_url=CONFIG.ollama_url, timeout=30.0)


class EmbeddingError(RuntimeError):
    """Raised when Ollama is unreachable or returns an unexpected response."""


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = sum(x * x for x in vec) ** 0.5
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]


def embed(text: str) -> list[float]:
    """Return an L2-normalized embedding for ``text``.

    Raises :class:`EmbeddingError` if Ollama is not running or the model is
    missing — callers in the collector path should catch this and fail silently
    so they never block the tool that triggered them.
    """
    text = (text or "").strip()
    if not text:
        raise EmbeddingError("Cannot embed empty text.")
    try:
        resp = _client.post(
            "/api/embeddings",
            json={"model": CONFIG.model, "prompt": text},
        )
        resp.raise_for_status()
    except httpx.HTTPError as exc:  # connection refused, timeout, 404 model, etc.
        raise EmbeddingError(
            f"Ollama request failed ({exc}). Is `ollama serve` running and "
            f"`ollama pull {CONFIG.model}` done?"
        ) from exc

    data = resp.json()
    vec = data.get("embedding")
    if not isinstance(vec, list) or not vec:
        raise EmbeddingError(f"Unexpected Ollama response: {data!r}")
    return _l2_normalize([float(x) for x in vec])


def to_blob(vec: list[float]) -> bytes:
    """Pack a vector into a compact float32 blob for SQLite storage."""
    return array.array("f", vec).tobytes()


def from_blob(blob: bytes) -> list[float]:
    """Unpack a float32 blob back into a Python list."""
    a = array.array("f")
    a.frombytes(blob)
    return a.tolist()
