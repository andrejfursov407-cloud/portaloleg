#!/usr/bin/env bash
# Включает обновление из админ-панели.
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"
command -v systemctl >/dev/null || exit 0
mkdir -p "$APP_DIR/updates"; chown 10001 "$APP_DIR/updates"
cat > /etc/systemd/system/stan2000-update.service <<UNIT
[Service]
Type=oneshot
Environment=APP_DIR=$APP_DIR
ExecStart=/usr/bin/env bash $APP_DIR/deploy/web-update.sh
UNIT
cat > /etc/systemd/system/stan2000-update.path <<UNIT
[Path]
PathExists=$APP_DIR/updates/pending.zip
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now stan2000-update.path
touch "$APP_DIR/updates/agent"
