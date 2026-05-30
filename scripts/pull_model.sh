#!/usr/bin/env bash
# Pull the local embedding model used by Context Engine.
# Requires Ollama installed and `ollama serve` running.
set -euo pipefail

MODEL="${1:-nomic-embed-text}"

if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama is not installed. Install it from https://ollama.com first." >&2
  exit 1
fi

echo "Pulling embedding model: $MODEL"
ollama pull "$MODEL"
echo "Done. Available models:"
ollama list
