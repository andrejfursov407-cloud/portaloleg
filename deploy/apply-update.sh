#!/usr/bin/env bash
# Apply a signed-by-hash release archive created for ЭнергоСлужба СТАН2000.
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"
ARCHIVE="${1:-}"
if [[ -z "$ARCHIVE" || ! -f "$ARCHIVE" ]]; then
  echo "Использование: sudo bash deploy/apply-update.sh /путь/к/energosluzhba-update-vX.Y.Z.zip" >&2
  exit 2
fi
if [[ ! -f "$APP_DIR/.env" || ! -f "$APP_DIR/docker-compose.yml" ]]; then
  echo "Не найдено установленное приложение в $APP_DIR" >&2; exit 2
fi
for cmd in unzip rsync python3 tar; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    apt-get update -qq
    apt-get install -y -qq unzip rsync python3 tar
    break
  fi
done
TMP="$(mktemp -d)"
cleanup(){ rm -rf "$TMP"; }
trap cleanup EXIT
mkdir -p "$TMP/package"
unzip -q "$ARCHIVE" -d "$TMP/package"
ROOT="$TMP/package"
[[ -f "$ROOT/update.json" && -f "$ROOT/VERSION" ]] || { echo "В архиве отсутствует update.json или VERSION" >&2; exit 3; }
python3 - "$ROOT/update.json" "$ROOT/VERSION" <<'PY'
import json,sys
m=json.load(open(sys.argv[1],encoding='utf-8'))
v=open(sys.argv[2],encoding='utf-8').read().strip()
if m.get('product')!='energosluzhba-stan2000' or m.get('version')!=v:
    raise SystemExit('Некорректный манифест обновления')
if not m.get('minimum_updater_version'):
    raise SystemExit('В манифесте не указана версия установщика')
PY
# Reject archive path traversal before copying any files.
python3 - "$ARCHIVE" <<'PY'
import sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    for n in z.namelist():
        if n.startswith('/') or '..' in n.split('/'):
            raise SystemExit('В архиве обнаружен небезопасный путь: '+n)
PY
NEW_VERSION="$(cat "$ROOT/VERSION")"
OLD_VERSION="$(cat "$APP_DIR/VERSION" 2>/dev/null || echo unknown)"
if [[ "$NEW_VERSION" == "$OLD_VERSION" ]]; then echo "Версия $NEW_VERSION уже установлена."; exit 0; fi
STAMP="$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$APP_DIR/backups" "$APP_DIR/.update-staging"
# Ensure the copy utility is available before touching the installation.
if ! command -v rsync >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq rsync
fi
# Database backup before changing application files.
if [[ -f "$APP_DIR/deploy/backup.sh" ]]; then bash "$APP_DIR/deploy/backup.sh"; fi
# Preserve rollback copy of code (never include .env, instance uploads or backups).
mkdir -p "$APP_DIR/backups/rollback-$STAMP"
rsync -a --delete --exclude='/.env' --exclude='/updates/' --exclude='/instance/' --exclude='/backups/' --exclude='/.git/' \
  "$APP_DIR/" "$APP_DIR/backups/rollback-$STAMP/"
tar -czf "$APP_DIR/backups/code-$OLD_VERSION-$STAMP.tar.gz" --exclude='./.env' --exclude='./updates' --exclude='./instance' --exclude='./backups' --exclude='./.git' -C "$APP_DIR" .
# Copy release contents while retaining server secrets and persistent data.
rsync -a --delete \
  --exclude='/.env' --exclude='/updates/' --exclude='/instance/' --exclude='/backups/' --exclude='/.git/' \
  "$ROOT/" "$APP_DIR/"
cd "$APP_DIR"
APP_DIR="$APP_DIR" bash deploy/setup-web-update.sh
docker compose up -d --build
HEALTHY=0
for i in $(seq 1 45); do
  if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2)" >/dev/null 2>&1; then
    HEALTHY=1
    break
  fi
  sleep 2
done
if [[ "$HEALTHY" -ne 1 ]]; then
  echo "Проверка здоровья не пройдена. Возвращаю предыдущую версию кода." >&2
  rsync -a --delete --exclude='/.env' --exclude='/updates/' --exclude='/instance/' --exclude='/backups/' --exclude='/.git/' \
    "$APP_DIR/backups/rollback-$STAMP/" "$APP_DIR/" 2>/dev/null || true
  docker compose up -d --build || true
  exit 1
fi
docker compose ps
echo "Обновление $OLD_VERSION → $NEW_VERSION установлено. База и загруженные файлы сохранены."
