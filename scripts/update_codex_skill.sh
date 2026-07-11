#!/bin/sh
set -eu

SKILL_NAME="next-day-trade-plan"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
SOURCE_DIR="$REPO_DIR/$SKILL_NAME"
CODEX_HOME_DIR=${CODEX_HOME:-"$HOME/.codex"}
DEST_DIR="$CODEX_HOME_DIR/skills/$SKILL_NAME"
PULL=true
CHECK_ONLY=false

usage() {
  printf '%s\n' \
    "Usage: $0 [--check] [--no-pull]" \
    "" \
    "  --check    Compare the repository skill with the installed copy." \
    "  --no-pull  Install the current checkout without pulling origin/main."
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --check)
      CHECK_ONLY=true
      ;;
    --no-pull)
      PULL=false
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

if [ ! -f "$SOURCE_DIR/SKILL.md" ]; then
  printf 'Source skill is missing: %s\n' "$SOURCE_DIR/SKILL.md" >&2
  exit 2
fi

if [ "$CHECK_ONLY" = true ]; then
  if [ ! -f "$DEST_DIR/SKILL.md" ]; then
    printf 'NOT_INSTALLED %s\n' "$DEST_DIR"
    exit 1
  fi
  if diff -qr --exclude='__pycache__' --exclude='*.pyc' "$SOURCE_DIR" "$DEST_DIR" >/dev/null; then
    printf 'UP_TO_DATE %s\n' "$DEST_DIR"
    exit 0
  fi
  printf 'UPDATE_AVAILABLE %s\n' "$DEST_DIR"
  diff -qr --exclude='__pycache__' --exclude='*.pyc' "$SOURCE_DIR" "$DEST_DIR" || true
  exit 1
fi

if [ "$PULL" = true ]; then
  if [ -n "$(git -C "$REPO_DIR" status --porcelain)" ]; then
    printf '%s\n' "Repository has local changes; refusing to pull." >&2
    printf '%s\n' "Commit/stash them, or use --no-pull to install the current checkout." >&2
    exit 2
  fi
  git -C "$REPO_DIR" pull --ff-only origin main
fi

mkdir -p "$DEST_DIR"
rsync -a --delete --exclude '__pycache__/' --exclude '*.pyc' "$SOURCE_DIR/" "$DEST_DIR/"

if [ ! -f "$DEST_DIR/SKILL.md" ]; then
  printf 'Installation verification failed: %s\n' "$DEST_DIR/SKILL.md" >&2
  exit 2
fi

if ! diff -qr --exclude='__pycache__' --exclude='*.pyc' "$SOURCE_DIR" "$DEST_DIR" >/dev/null; then
  printf 'Installation differs from source after sync.\n' >&2
  diff -qr --exclude='__pycache__' --exclude='*.pyc' "$SOURCE_DIR" "$DEST_DIR" || true
  exit 2
fi

COMMIT=$(git -C "$REPO_DIR" rev-parse --short HEAD 2>/dev/null || printf 'unknown')
printf 'INSTALLED %s commit=%s\n' "$DEST_DIR" "$COMMIT"
printf '%s\n' "Open a new Codex task or restart Codex to reload the skill metadata."
