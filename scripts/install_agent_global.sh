#!/bin/sh
# Preview-by-default global hook setup for one agent (works natively and inside containers, VMs, or Cage).
#
# Usage:
#   sh scripts/install_agent_global.sh [options]
#
# Defaults to --dry-run (no files changed). Pass --apply after reviewing the preview.
#
# Options:
#   --agent AGENT       Target agent: claude-code (default), codex, or antigravity
#   --folder DIR        Folder to watch (defaults to current git repo root, or pass --add-folder)
#   --add-folder DIR    Add folder to existing watched folders instead of replacing
#   --exclude DIR       Folder to leave alone (repeatable)
#   --storage MODE      Local storage mode: private (default for isolated setups) or repo
#   --env LABEL         Optional environment label (e.g. cage, container, vm); omitted if empty
#   --lang LANG         Template language: en or zh
#   --create            Allow creating records in new projects (default: --no-create)
#   --apply             Actually write the config and hooks (default: preview only)
#   -h, --help          Show this help
set -eu

AGENT="claude-code"
STORAGE="private"
ENV_LABEL=""
LANG_OPT=""
CREATE_MODE="no-create"
APPLY=0
FOLDER_ARGS=""
ADD_FOLDER_ARGS=""
EXCLUDE_ARGS=""

usage() {
  sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
}

# Build safe argument lists using positional array via a helper script in sh-portable fashion.
set -- "$@"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --agent) AGENT="$2"; shift 2 ;;
    --folder) FOLDER_ARGS="${FOLDER_ARGS}${FOLDER_ARGS:+
}$2"; shift 2 ;;
    --add-folder) ADD_FOLDER_ARGS="${ADD_FOLDER_ARGS}${ADD_FOLDER_ARGS:+
}$2"; shift 2 ;;
    --exclude) EXCLUDE_ARGS="${EXCLUDE_ARGS}${EXCLUDE_ARGS:+
}$2"; shift 2 ;;
    --storage) STORAGE="$2"; shift 2 ;;
    --env) ENV_LABEL="$2"; shift 2 ;;
    --lang) LANG_OPT="$2"; shift 2 ;;
    --create) CREATE_MODE="create"; shift 1 ;;
    --no-create) CREATE_MODE="no-create"; shift 1 ;;
    --apply) APPLY=1; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

SHIFTNOTE_BIN="$(command -v shiftnote 2>/dev/null || true)"
if [ -z "$SHIFTNOTE_BIN" ]; then
  echo "shiftnote: not found on PATH for non-interactive shells." >&2
  echo "Install shiftnote in this environment (e.g. pipx install shiftnote or pip install --user shiftnote) and ensure its bin directory is on PATH." >&2
  exit 1
fi

if [ -z "$FOLDER_ARGS" ] && [ -z "$ADD_FOLDER_ARGS" ]; then
  ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -z "$ROOT" ]; then
    echo "shiftnote: not inside a git repository; pass --folder DIR or --add-folder DIR." >&2
    exit 1
  fi
  FOLDER_ARGS="$ROOT"
fi

MODE="PREVIEW"
if [ "$APPLY" -eq 1 ]; then
  MODE="APPLY"
fi
echo "=== shiftnote isolated/single-agent setup ($MODE) ==="
echo "OS:         $(uname -s) ($(uname -m))"
echo "shiftnote:  $SHIFTNOTE_BIN ($("$SHIFTNOTE_BIN" --version 2>/dev/null || echo unknown))"
echo "Target:     $AGENT"
echo "Storage:    $STORAGE"
if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then
  echo "Claude dir: CLAUDE_CONFIG_DIR is set"
fi
if [ -n "${CODEX_HOME:-}" ]; then
  echo "Codex dir:  CODEX_HOME is set"
fi
echo ""

set -- install "$AGENT" --global --storage "$STORAGE"
if [ "$CREATE_MODE" = "no-create" ]; then
  set -- "$@" --no-create
fi
if [ -n "$ENV_LABEL" ]; then
  set -- "$@" --env "$ENV_LABEL"
fi
if [ -n "$LANG_OPT" ]; then
  set -- "$@" --lang "$LANG_OPT"
fi

OLD_IFS="$IFS"
IFS='
'
for dir in $FOLDER_ARGS; do
  [ -n "$dir" ] && set -- "$@" --folder "$dir"
done
for dir in $ADD_FOLDER_ARGS; do
  [ -n "$dir" ] && set -- "$@" --add-folder "$dir"
done
for dir in $EXCLUDE_ARGS; do
  [ -n "$dir" ] && set -- "$@" --exclude "$dir"
done
IFS="$OLD_IFS"

if [ "$APPLY" -eq 0 ]; then
  set -- "$@" --dry-run
fi

"$SHIFTNOTE_BIN" "$@"

if [ "$APPLY" -eq 1 ]; then
  echo ""
  echo "=== Running shiftnote doctor --agent $AGENT ==="
  "$SHIFTNOTE_BIN" doctor --agent "$AGENT" || true
else
  echo ""
  echo "Re-run with --apply to write these settings."
fi
