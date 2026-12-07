#!/usr/bin/env bash
# Деплой OOT Web на Ubuntu 20.04/22.04/24.04. Запускать под root (или с sudo).
# Использование:
#   bash deploy.sh                        # базовый деплой (HTTP, порт 8000)
#   OOT_HOST=oot.example.local bash deploy.sh   # с HTTPS (Caddy, порты 80/443)
# Новые пользователи:
#   OOT_USERS='ivanov:editor:"Иванов И.И.";petrov:approver:"Петров П.П.";admin1:admin:"Администратор"' bash deploy.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/oot}"
REPO="${REPO:-https://github.com/Zhmot666/Trends.git}"
OOT_HOST="${OOT_HOST:-}"
USERS="${OOT_USERS:-}"

say() { echo "[deploy] $*"; }

# ---------- 1. Системные пакеты ----------
say "Устанавливаю git и docker..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
  usermod -aG docker "$USER" 2>/dev/null || true
fi
docker compose version >/dev/null 2>&1 || say "WARNING: docker compose plugin не найден"

# ---------- 2. Код ----------
if [ -d "$APP_DIR/.git" ]; then
  say "Код уже в $APP_DIR, обновляю (git pull)..."
  git -C "$APP_DIR" fetch --all
  git -C "$APP_DIR" checkout main
  git -C "$APP_DIR" pull --ff-only
else
  say "Клонирую $REPO -> $APP_DIR"
  git clone "$REPO" "$APP_DIR"
fi
git -C "$APP_DIR" rev-parse HEAD

# ---------- 3. Проверка ПО (манифест) ----------
say "Проверяю манифест установки..."
docker compose -f "$APP_DIR/docker-compose.yml" run --rm oot python manifest.py verify

# ---------- 4. Запуск ----------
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

# ---------- 5. Пользователи ----------
if [ -n "$USERS" ]; then
  say "Создаю пользователей..."
  IFS=';' read -ra LIST <<< "$USERS"
  for spec in "${LIST[@]}"; do
    [ -z "$spec" ] && continue
    # формат: login:role:"full name"
    login="${spec%%:*}"; rest="${spec#*:}"
    role="${rest%%:*}"; rest2="${rest#*:}"
    fname="${rest2#\"}"; fname="${fname%%\"}"
    if docker compose exec oot python manage.py list-users | grep -q "^$login	"; then
      say "  пользователь $login уже существует, пропускаю"
      continue
    fi
    # временный пароль: 16 символов, 3 вида; передаётся через stdin-окружение процесса
    tmp=$(python3 - <<'PY' 2>/dev/null || head -c16 /dev/urandom | base64 | tr -d '/+=' | cut -c1-16)
import secrets,string
chars=string.ascii_letters+string.digits
print(''.join(secrets.choice(chars) for _ in range(16)))
PY
)
    docker compose exec oot python manage.py add-user "$login" --role "$role" --full-name "$fname" --password "$tmp"
    say "  пользователь $login ($role) создан. ВРЕМЕННЫЙ ПАРОЛЬ: $tmp  (передать лично, сменить при первом входе)"
  done
fi

# ---------- 6. Проверки ----------
say "Финальные проверки..."
docker compose exec oot python manage.py verify-install
docker compose exec oot python manage.py verify-data
docker compose exec oot python manage.py verify-audit
if curl -fsS -o /dev/null "http://localhost:8000/" 2>/dev/null || curl -fsSk -o /dev/null "https://$OOT_HOST/" 2>/dev/null; then
  say "HTTP-проверка: ОК"
else
  say "WARNING: HTTP-проверка не пройдена — проверьте docker compose logs oot"
fi
say "Готово. Операционные шаги (см. README): брандмауэр, DNS, NTP, cron-бэкапы:"
say "  - бэкап ежедневно:  cd $APP_DIR && docker compose exec oot python manage.py backup"
say "  - последний хеш журнала записать ВНЕ сервера:  manage.py verify-audit"
