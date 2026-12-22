#!/usr/bin/env bash
set -Eeuo pipefail

REPO_URL="${1:-https://github.com/andrejfursov407-cloud/energosluzhba-stan2000.git}"
DOMAIN_INPUT="${2:-}"
APP_DIR="${APP_DIR:-/opt/energosluzhba-stan2000}"

if [[ $EUID -ne 0 ]]; then
  echo "Запустите установщик с sudo: sudo bash install-ubuntu.sh <GitHub-репозиторий> [домен]" >&2
  exit 1
fi
ask_domain() {
  if [[ -n "$DOMAIN_INPUT" ]]; then return; fi
  local answer=""
  if [[ -r /dev/tty ]]; then
    printf "Домен сайта (например, portal.company.ru). Если домена пока нет, нажмите Enter: " >/dev/tty
    read -r answer </dev/tty || true
  fi
  DOMAIN_INPUT="$answer"
  if [[ -z "$DOMAIN_INPUT" ]]; then
    echo "Домен не указан: будет настроен временный HTTP-доступ на порту 80."
    return
  fi
  DOMAIN_INPUT="${DOMAIN_INPUT#http://}"
  DOMAIN_INPUT="${DOMAIN_INPUT#https://}"
  DOMAIN_INPUT="${DOMAIN_INPUT%%/*}"
  if [[ ! "$DOMAIN_INPUT" =~ ^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$ ]]; then
    echo "Некорректное имя домена: $DOMAIN_INPUT" >&2
    exit 1
  fi
}
ask_domain

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl git openssl openssh-client

if ! docker compose version >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
    "${UBUNTU_CODENAME:-$VERSION_CODENAME}" "$(dpkg --print-architecture)" \
    > /etc/apt/sources.list.d/docker.sources
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker

if [[ -d "$APP_DIR/.git" ]]; then
  echo "Найден существующий Git checkout: $APP_DIR"
  git -C "$APP_DIR" pull --ff-only
elif [[ -e "$APP_DIR" ]]; then
  echo "Каталог $APP_DIR уже существует, но не является Git-репозиторием." >&2
  echo "Переместите его или задайте APP_DIR для установки в другой каталог." >&2
  exit 1
else
  mkdir -p "$(dirname "$APP_DIR")"
  git clone --depth 1 "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

if [[ ! -f .env ]]; then
  DB_PASSWORD="$(openssl rand -hex 32)"
  FLASK_SECRET="$(openssl rand -hex 48)"
  if [[ -n "$DOMAIN_INPUT" ]]; then
    SITE_ADDRESS="$DOMAIN_INPUT"
    COOKIE_SECURE=true
    echo "Домен: $DOMAIN_INPUT. Убедитесь, что DNS A/AAAA указывает на этот сервер и порты 80/443 доступны."
  else
    SITE_ADDRESS=":80"
    COOKIE_SECURE=false
    echo "ВНИМАНИЕ: установлен HTTP без TLS. Для установки PWA на телефоны и защищённого доступа нужен HTTPS-домен."
  fi
  cat > .env <<EOF
SITE_ADDRESS=$SITE_ADDRESS
COOKIE_SECURE=$COOKIE_SECURE
POSTGRES_DB=energosluzhba
POSTGRES_USER=energosluzhba
POSTGRES_PASSWORD=$DB_PASSWORD
SECRET_KEY=$FLASK_SECRET
GUNICORN_WORKERS=2
GUNICORN_THREADS=4
EOF
  chmod 600 .env
else
  echo "Найден существующий .env — настройки и пароли не перезаписываются."
fi

docker compose up -d --build


echo ""
echo "=============================================="
echo "ЭнергоСлужба СТАН2000 запущена."
echo "Каталог: $APP_DIR"
echo "Проверьте статус: cd $APP_DIR && docker compose ps"
echo "Создайте первого администратора командой:"
echo "  cd $APP_DIR && docker compose exec web flask --app app:create_app create-admin"
if [[ -n "$DOMAIN_INPUT" ]]; then
  echo "Адрес: https://$DOMAIN_INPUT"
else
  echo "Адрес: http://IP_СЕРВЕРА (временный режим без HTTPS)"
fi
echo "=============================================="
APP_DIR="$APP_DIR" bash "$APP_DIR/deploy/setup-web-update.sh"
cd "$APP_DIR" && docker compose up -d
