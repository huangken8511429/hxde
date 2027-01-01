#!/usr/bin/env bash
# capture-session.sh — hxde SessionEnd hook.
#
# Records failure signals from an ordinary Claude Code session (one that did
# not run /hxde-flow) as one line in <cwd>/.hxde/traces/sessions.jsonl, so
# Loop 3 (hxde-hill-climb) can see those failures too. This file is a thin
# shell: all transcript parsing lives in scripts/extract_session_signals.py.
#
# Scope:
#   - Only fires when CWD has a .hxde/ directory. Unlike require-point.sh,
#     a points/ directory alone does NOT count: capture writes into
#     .hxde/traces/, and this hook must never create .hxde/ in a project
#     that only has points/. Any other project is unaffected.
#
# Escape hatches (in order of evaluation):
#   1. Env var:     HXDE_SKIP_SESSION_CAPTURE=1
#   2. Marker file: <cwd>/.hxde/skip-session-capture
#   (The extractor checks the same marker again before it writes.)
#
# Safe degradation:
#   - No jq       -> CWD falls back to $PWD (the extractor re-reads cwd from stdin).
#   - No python3  -> exit 0, nothing captured.
#   - Extractor missing -> exit 0, nothing captured.
#   - Extractor fails   -> one line on stderr, still exit 0.
#
# Behaviour:
#   - ALWAYS exit 0: capture must never block or fail the end of a session.
#   - Never writes to stdout, so the session-end screen stays clean.
#   - The extractor enforces its own time budget (--deadline-seconds, default 8).

set -u

INPUT="$(cat 2>/dev/null || true)"

# 1. Env var escape hatch
if [ "${HXDE_SKIP_SESSION_CAPTURE:-}" = "1" ]; then
  exit 0
fi

CWD=""
if command -v jq >/dev/null 2>&1; then
  CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // empty' 2>/dev/null || true)"
fi
[ -z "$CWD" ] && CWD="$PWD"

# 2. Marker file escape hatch
if [ -e "$CWD/.hxde/skip-session-capture" ]; then
  exit 0
fi

# Only capture inside projects that already have .hxde/ (points/ alone is not enough).
[ -d "$CWD/.hxde" ] || exit 0

command -v python3 >/dev/null 2>&1 || exit 0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
[ -n "$SCRIPT_DIR" ] || exit 0
EXTRACTOR="$SCRIPT_DIR/../scripts/extract_session_signals.py"
[ -f "$EXTRACTOR" ] || exit 0

if ! printf '%s' "$INPUT" | python3 "$EXTRACTOR" --hook >/dev/null 2>&1; then
  echo "hxde capture-session: extraction failed (non-fatal)" >&2
fi

exit 0
