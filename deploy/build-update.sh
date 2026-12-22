#!/usr/bin/env bash
# Собирает обновление в ОДИН файл: sudo bash energosluzhba-update-vX.Y.Z.sh
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(cat "$ROOT/VERSION")"
OUT="$(realpath -m "${1:-$ROOT/energosluzhba-update-v${VERSION}.sh}")"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cd "$ROOT"
zip -qr "$TMP/p.zip" . -x '.git/*' '.env' 'instance/*' 'updates/*' 'backups/*' '.pytest_cache/*' '*__pycache__/*' '*.pyc' '*.sqlite3' 'energosluzhba-update-*'
cat > "$OUT" <<'STUB'
#!/usr/bin/env bash
set -Eeuo pipefail
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
command -v unzip >/dev/null || { apt-get update -qq; apt-get install -y -qq unzip; }
LINE=$(awk '/^__ARCHIVE__$/{print NR+1; exit}' "$0")
tail -n +"$LINE" "$0" > "$T/update.zip"
unzip -p "$T/update.zip" deploy/apply-update.sh > "$T/apply.sh"
bash "$T/apply.sh" "$T/update.zip"
exit 0
__ARCHIVE__
STUB
cat "$TMP/p.zip" >> "$OUT"
echo "Создано: $OUT"
