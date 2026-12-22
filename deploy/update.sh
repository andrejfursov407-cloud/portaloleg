#!/usr/bin/env bash
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"
cd "$APP_DIR"
git pull --ff-only
docker compose up -d --build
docker compose ps
