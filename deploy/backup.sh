#!/usr/bin/env bash
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
cd "$APP_DIR"
mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
set -a; source .env; set +a
docker compose exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > "$BACKUP_DIR/db-$STAMP.sql"
WEB_CONTAINER="$(docker compose ps -q web)"
if [[ -z "$WEB_CONTAINER" ]]; then
  echo "Контейнер web не запущен — резервная копия загрузок не создана." >&2
  exit 1
fi
UPLOAD_VOLUME="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/instance/uploads"}}{{.Name}}{{end}}{{end}}' "$WEB_CONTAINER")"
if [[ -z "$UPLOAD_VOLUME" ]]; then
  echo "Не удалось определить Docker volume app_uploads." >&2
  exit 1
fi
docker run --rm -v "$UPLOAD_VOLUME:/source:ro" -v "$BACKUP_DIR:/backup" alpine:3.20 \
  sh -c "tar -czf /backup/uploads-$STAMP.tar.gz -C /source ."
chmod 600 "$BACKUP_DIR"/*
echo "Резервная копия создана в $BACKUP_DIR"
