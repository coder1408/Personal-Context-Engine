#!/usr/bin/env bash
# Install the context-engine terminal collector into your shell rc file.
#
# It captures each command you run (minus obvious noise/secrets, filtered on the
# Python side) and ingests it in the background so your prompt is never blocked.
#
# Usage:
#   bash scripts/install_shell_hook.sh           # auto-detect bash/zsh
#   bash scripts/install_shell_hook.sh --uninstall
#
# Re-running is safe (idempotent): it replaces the managed block, never stacks it.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$REPO_ROOT/src"
# Prefer the con_eng conda interpreter if present, else fall back to python3.
PYTHON="${CONTEXT_ENGINE_PYTHON:-$HOME/miniconda3/envs/con_eng/bin/python}"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3)"

MARK_BEGIN="# >>> context-engine terminal collector >>>"
MARK_END="# <<< context-engine terminal collector <<<"

detect_rc() {
  case "${SHELL:-}" in
    *zsh)  echo "$HOME/.zshrc" ;;
    *)     echo "$HOME/.bashrc" ;;
  esac
}

RC="$(detect_rc)"
UNINSTALL=0
[ "${1:-}" = "--uninstall" ] && UNINSTALL=1

# Remove any existing managed block first (keeps the file clean & idempotent).
if [ -f "$RC" ] && grep -qF "$MARK_BEGIN" "$RC"; then
  cp "$RC" "$RC.bak.$(date +%s)"
  sed -i "/$(printf '%s' "$MARK_BEGIN" | sed 's/[][\.*^$/]/\\&/g')/,/$(printf '%s' "$MARK_END" | sed 's/[][\.*^$/]/\\&/g')/d" "$RC"
  echo "Removed previous context-engine block from $RC"
fi

if [ "$UNINSTALL" -eq 1 ]; then
  echo "Uninstalled. Restart your shell."
  exit 0
fi

# zsh uses preexec (fires with the exact command); bash uses a DEBUG-trap shim.
if [[ "$RC" == *zshrc ]]; then
  HOOK_BODY=$(cat <<EOF
$MARK_BEGIN
_context_engine_log() {
  ( PYTHONPATH="$SRC_DIR" "$PYTHON" -m context_engine.ingest --source terminal -- "\$1" >/dev/null 2>&1 & )
}
autoload -Uz add-zsh-hook 2>/dev/null && add-zsh-hook preexec _context_engine_log
$MARK_END
EOF
)
else
  HOOK_BODY=$(cat <<EOF
$MARK_BEGIN
_context_engine_log() {
  [ -n "\$COMP_LINE" ] && return                       # skip completion
  [ "\$BASH_COMMAND" = "\$PROMPT_COMMAND" ] && return
  ( PYTHONPATH="$SRC_DIR" "$PYTHON" -m context_engine.ingest --source terminal -- "\$BASH_COMMAND" >/dev/null 2>&1 & )
}
trap '_context_engine_log' DEBUG
$MARK_END
EOF
)
fi

printf '\n%s\n' "$HOOK_BODY" >> "$RC"
echo "Installed terminal collector into $RC"
echo "Python: $PYTHON"
echo "Run:  source $RC   (or open a new terminal) to activate."
