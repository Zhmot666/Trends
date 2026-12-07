#!/usr/bin/env bash
# Деплой OOT Web на Ubuntu 20.04/22.04/24.04. Запускать под root (или с sudo).
# Использование:
#   bash deploy.sh                                 # базовый деплой (HTTP, порт 8000)
#   OOT_HOST=oot.example.local bash deploy.sh      # с HTTPS (Caddy, порты 80/443)
#   OOT_USERS='ivanov:editor:Иванов И.И.;petrov:approver:Петров П.П.' bash deploy.sh
# Повторный запуск безопасен: код обновляется (git pull), существующие пользователи пропускаются.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/oot}"
REPO="${REPO:-https://github.com/Zhmot666/Trends.git}"
OOT_HOST="${OOT_HOST:-}"
USERS="${OOT_USERS:-}"

say() { echo "[deploy] $*"; }

# ---------- 0. Занятость портов хоста ----------
# Сервер может уже иметь другие контейнеры: проверяем порты ДО запуска.
# Базовый профиль: OOT_PORT (8000). HTTPS-профиль: OOT_HTTP_PORT (80), OOT_HTTPS_PORT (443).
port_in_use() { ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$1\$"; }
if [ -n "$OOT_HOST" ]; then
  PORTS_CHECK=("${OOT_HTTP_PORT:-80}" "${OOT_HTTPS_PORT:-443}")
else
  PORTS_CHECK=("${OOT_PORT:-8000}")
fi
for p in "${PORTS_CHECK[@]}"; do
  if port_in_use "$p"; then
    say "ОШИБКА: порт $p уже занят на сервере (другим сервисом)."
    say "Освободите его или задайте свободный: OOT_PORT (HTTP) / OOT_HTTP_PORT, OOT_HTTPS_PORT (HTTPS)."
    exit 1
  fi
done

# ---------- 1. Системные пакеты ----------
say "Проверяю системные пакеты (git, docker)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates
if ! command -v docker >/dev/null 2>&1; then
  say "Устанавливаю docker..."
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null 2>&1 || { say "ОШИБКА: docker compose plugin не найден"; exit 1; }

# ---------- 2. Код ----------
if [ -d "$APP_DIR/.git" ]; then
  say "Код уже в $APP_DIR - обновляю (git pull)..."
  git -C "$APP_DIR" fetch --all
  git -C "$APP_DIR" checkout main
  git -C "$APP_DIR" pull --ff-only
else
  say "Клонирую $REPO -> $APP_DIR"
  git clone "$REPO" "$APP_DIR"
fi
say "Коммит: $(git -C "$APP_DIR" rev-parse --short HEAD)"

# ---------- 3. Запуск ----------
cd "$APP_DIR"
if [ -n "$OOT_HOST" ]; then
  say "Поднимаю с HTTPS (Caddy, хост: $OOT_HOST)..."
  OOT_HOST="$OOT_HOST" docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
else
  say "Поднимаю базовый профиль (HTTP, порт 8000)..."
  docker compose up -d --build
fi
sleep 3
docker compose ps

# ---------- 4. Проверки ПО и данных ----------
say "Проверяю манифест установки, целостность БД и журнал..."
docker compose exec oot python manifest.py verify
docker compose exec oot python manage.py verify-install
docker compose exec oot python manage.py verify-data
docker compose exec oot python manage.py verify-audit
say "Последний хеш журнала - записать ВНЕ сервера (для управления изменениями):"
docker compose exec oot python manage.py verify-audit

# ---------- 5. Пользователи ----------
if [ -n "$USERS" ]; then
  say "Создаю пользователей..."
  IFS=';' read -r -a LIST <<< "$USERS"
  for spec in "${LIST[@]}"; do
    [ -z "$spec" ] && continue
    # формат: login:role:ФИО  (ФИО без кавычек; ';' в ФИО не поддерживается)
    login="${spec%%:*}"; rest="${spec#*:}"
    role="${rest%%:*}"; fname="${rest#*:}"
    if docker compose exec oot python manage.py list-users | grep -q "^${login}\t"; then
      say "  пользователь $login уже существует - пропускаю"
      continue
    fi
    # временный пароль: 12 случайных символов + фиксированные буквы/цифра/спецсимвол
    tmp=$(head -c 24 /dev/urandom | base64 | tr -d '/+=' | cut -c1-12)
    tmp="${tmp}Aa1!"
    docker compose exec oot python manage.py add-user "$login" --role "$role" --full-name "$fname" --password "$tmp"
    say "  пользователь $login ($role) создан. ВРЕМЕННЫЙ ПАРОЛЬ: $tmp  (передать лично, смена при первом входе)"
  done
fi

# ---------- 6. HTTP-проверка ----------
if [ -n "$OOT_HOST" ]; then
  probe="https://${OOT_HOST}:${OOT_HTTPS_PORT:-443}/"
else
  probe="http://localhost:${OOT_PORT:-8000}/"
fi
if curl -fsSk -o /dev/null "$probe"; then
  say "HTTP-проверка: ОК ($probe)"
else
  say "ОШИБКА: HTTP-проверка не пройдена - смотрите: docker compose logs oot"
  exit 1
fi

say "Готово. Операционные шаги: брандмауэр (80/443 или 8000), DNS, NTP, cron-бэкап:"
say "  cd $APP_DIR && docker compose exec oot python manage.py backup   # ежедневно"
