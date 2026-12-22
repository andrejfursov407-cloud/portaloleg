#!/usr/bin/env bash
set -Eeuo pipefail

REMOTE_URL="${1:-}"
if [[ -z "$REMOTE_URL" ]]; then
  echo "Usage: bash deploy/publish-github.sh <git-remote-url>" >&2
  echo "Example: bash deploy/publish-github.sh git@github.com:OWNER/energosluzhba-stan2000.git" >&2
  exit 2
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  echo "Refusing to publish: .env exists. Remove it first; secrets must never enter Git." >&2
  exit 1
fi
if [[ -d instance || -d backups ]]; then
  echo "Warning: local instance/backups data exists. These paths are ignored by Git, but verify they contain no files you intend to publish."
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git init
fi

git add -A
if ! git diff --cached --quiet; then
  git commit -m "Initial release: EnergoSluzhba STAN2000"
else
  echo "No staged changes to commit."
fi

git branch -M main
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$REMOTE_URL"
else
  git remote add origin "$REMOTE_URL"
fi

git push -u origin main
