#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(cat "$ROOT/VERSION")"
OUT="${1:-$ROOT/energosluzhba-update-v${VERSION}.zip}"
cd "$ROOT"
zip -qr "$OUT" . -x '.git/*' '.env' 'instance/*' 'backups/*' '.pytest_cache/*' '__pycache__/*' '*.pyc' '*.sqlite3'
sha256sum "$OUT" > "$OUT.sha256"
echo "Создано: $OUT"
echo "Контрольная сумма: $OUT.sha256"
