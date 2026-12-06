#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

QUIET=0
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --quiet|-q) QUIET=1 ;;
    --check) CHECK_ONLY=1 ;;
  esac
done

log() {
  if [ "$QUIET" -eq 0 ]; then
    echo "$@"
  fi
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "[veeco-setup] ERROR: python3 (3.11+) is required." >&2
  exit 1
fi

PY_OK="$(python3 -c 'import sys; print(int(sys.version_info >= (3, 11)))')"
if [ "$PY_OK" != "1" ]; then
  echo "[veeco-setup] ERROR: Python 3.11+ is required (found $(python3 --version))." >&2
  exit 1
fi

if ! command -v node >/dev/null 2>&1; then
  echo "[veeco-setup] WARN: node is not found; JS syntax & markdown checks require Node 20+." >&2
fi

if [ "$CHECK_ONLY" -eq 1 ]; then
  HOOKS_PATH="$(git config --get core.hooksPath 2>/dev/null || true)"
  if [ "$HOOKS_PATH" != ".githooks" ]; then
    echo "[veeco-setup] git core.hooksPath is '$HOOKS_PATH' (expected '.githooks'). Run: bash scripts/setup-dev.sh" >&2
    exit 1
  fi
  for hook in pre-commit commit-msg pre-push; do
    if [ ! -x ".githooks/$hook" ]; then
      echo "[veeco-setup] Missing executable .githooks/$hook" >&2
      exit 1
    fi
  done
  if [ ! -f ".agents/skills/veeco-dev-skill/SKILL.md" ]; then
    echo "[veeco-setup] Missing .agents/skills/veeco-dev-skill/SKILL.md" >&2
    exit 1
  fi
  log "[veeco-setup] OK: hooksPath=.githooks and veeco-dev-skill active."
  exit 0
fi

chmod +x .githooks/pre-commit .githooks/commit-msg .githooks/pre-push scripts/verify.sh scripts/setup-dev.sh scripts/bump-version.py scripts/wt.sh scripts/release-prepare.py 2>/dev/null || true

if [ -e ".git" ]; then
  git config core.hooksPath .githooks
  GIT_NAME="$(git config --get user.name 2>/dev/null || true)"
  GIT_EMAIL="$(git config --get user.email 2>/dev/null || true)"
  if [ -z "$GIT_NAME" ] || [ -z "$GIT_EMAIL" ]; then
    log "[veeco-setup] WARN: Git author identity is not configured. Set your own identity before committing:"
    log "  git config user.name \"<Your Name>\""
    log "  git config user.email \"<your@email>\""
  fi
fi

log "[veeco-setup] Active Git hooks: $(git config --get core.hooksPath || echo 'none')"
log "[veeco-setup] Primary engineering skill: .agents/skills/veeco-dev-skill/SKILL.md"
log "[veeco-setup] Start isolated worktrees with: make wt-new BRANCH=feat/<scope>-<slug>"
log "[veeco-setup] Run 'bash scripts/verify.sh --ci' before opening a PR."
