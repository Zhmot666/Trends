# Обновление OOT Web (шаг 2)

Новое: кнопка «Отчёт HTML»; журнал действий с цепочкой хешей; HTTPS через Caddy (необязательно).

Заменяются: Dockerfile, oot_web.py, manage.py, static/index.html. Добавляются: oot_report.py, static/report.js, test_web2.py, Caddyfile, docker-compose.https.yml.
Не меняются: oot_core.py, oot_storage.py, static/app.js, static/style.css, docker-compose.yml, test_web.py. Данные (том oot_data) сохраняются.

## Журнал действий
    docker compose exec oot python manage.py audit --limit 50
    docker compose exec oot python manage.py audit --limit 1000 --csv /tmp/audit.csv
    docker compose exec oot python manage.py verify-audit
verify-audit выводит последний хеш. Запишите его отдельно: тогда удаление хвоста журнала тоже будет заметно.
Журнал защищён от UPDATE/DELETE триггерами, а записи связаны хешами. Это защита от случайных и неаккуратных правок, а не от человека с полным доступом к файлу БД.

## HTTPS
    docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
Откройте https://localhost. Caddy выпускает сертификат своим локальным центром, поэтому браузер сначала покажет предупреждение.
Корневой сертификат: docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .  (его нужно добавить в доверенные на ПК пользователей, в домене — через GPO).
Для реального сервера задайте OOT_HOST (например, oot.example.local) и порты 80/443 должны быть свободны.

## Тесты
    pip install httpx
    python -m unittest -v test_web test_web2
