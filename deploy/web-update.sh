#!/usr/bin/env bash
# Запускается systemd на сервере, когда в админ-панель загрузили обновление.
set -uo pipefail
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"
DIR="$APP_DIR/updates"
[[ -f "$DIR/pending.zip" && ! -L "$DIR/pending.zip" ]] || { rm -f "$DIR/pending.zip"; exit 0; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mv "$DIR/pending.zip" "$T/update.zip"
# mv заменяет сам файл и не переходит по подложенным ссылкам
status(){ cp "$1" "$T/s"; chmod 644 "$T/s"; mv -fT "$T/s" "$DIR/status.txt"; }
echo "Устанавливается, подождите несколько минут." > "$T/log"; status "$T/log"
cp "$APP_DIR/deploy/apply-update.sh" "$T/apply.sh"
if APP_DIR="$APP_DIR" bash "$T/apply.sh" "$T/update.zip" > "$T/out" 2>&1; then R="Готово."; else R="Ошибка установки."; fi
{ echo "$R"; tail -n 8 "$T/out"; } > "$T/log"; status "$T/log"
