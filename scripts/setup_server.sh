#!/usr/bin/env bash
# Prepare a server (Ubuntu or Debian) for the Telegram panel. Guide: docs/VPS.md
#
#   sudo bash scripts/setup_server.sh     install Docker, create the folders, check .env, build
#   bash scripts/setup_server.sh --check  only check .env
#
# Safe to run again. Does not start the bot and never prints values from .env.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
COMPOSE_FILE=docker-compose.vps.yml
BOT_UID=1000 # user `bot` in Dockerfile

die() {
    echo "ОШИБКА: $*" >&2
    exit 1
}

check_env() {
    [ -f .env ] || die "нет файла $PWD/.env - скопируйте его со своего компьютера (docs/VPS.md, шаг 4)"
    local name value missing=()
    for name in TELEGRAM_BOT_TOKEN TELEGRAM_ADMIN_IDS TELEGRAM_CHAT_ID DMARKET_PUBLIC_KEY DMARKET_SECRET_KEY; do
        value="$(sed -n "s/^${name}=//p" .env | tail -n 1 | tr -d "\"' \r")"
        case "$value" in
            "" | your_*) missing+=("$name") ;;
        esac
    done
    [ "${#missing[@]}" -eq 0 ] || die "в .env не заполнено: ${missing[*]}"
    echo "Файл .env заполнен."
}

install_docker() {
    if docker compose version >/dev/null 2>&1; then
        echo "Docker уже установлен."
        return
    fi
    # https://docs.docker.com/engine/install/ubuntu/ and /debian/
    # shellcheck source=/dev/null
    . /etc/os-release
    case "$ID" in
        ubuntu | debian) ;;
        *) die "нужен сервер с Ubuntu или Debian, а здесь $ID" ;;
    esac
    echo "Устанавливаю Docker..."
    apt-get update
    apt-get install -y ca-certificates curl
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    cat >/etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/$ID
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
}

if [ "${1:-}" = "--check" ]; then
    check_env
    exit 0
fi

[ "$EUID" -eq 0 ] || die "запустите с sudo: sudo bash scripts/setup_server.sh"

install_docker
mkdir -p data logs
chown -R "$BOT_UID:$BOT_UID" data logs
check_env
chmod 600 .env
docker compose -f "$COMPOSE_FILE" build

echo
echo "Готово. Запуск:"
echo "  sudo docker compose -f $COMPOSE_FILE up -d"
