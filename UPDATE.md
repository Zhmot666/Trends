# OOT Web 1.1 — текущее состояние

Рабочая версия включает расчёт X-карты, исключение отдельных точек с обоснованием, неизменяемые версии данных, HTML-протокол вместо бумажной формы Приложения 1, журнал аудита с цепочкой хешей, электронные подписи, роли, HTTPS через Caddy и обновлённый интерфейс.

Схема БД: 4. Версия ПО: 1.1.0.

## Интерфейс
- вход в систему;
- таблица данных с вставкой из Excel;
- снятие точки с расчёта с обязательным обоснованием;
- карта, показатели расчёта и список событий;
- сохранение версии с причиной изменения;
- подписи «Выполнил» и «Согласовал»;
- журнал аудита и управление пользователями.

## Журнал действий
    docker compose exec oot python manage.py audit --limit 50
    docker compose exec oot python manage.py audit --limit 1000 --csv /tmp/audit.csv
    docker compose exec oot python manage.py verify-audit

`verify-audit` выводит последний хеш. Запишите его отдельно: тогда удаление хвоста журнала тоже будет заметно.
Журнал защищён от UPDATE/DELETE триггерами, а записи связаны хешами. Это защита от случайных правок, а не от человека с полным доступом к файлу БД.

## HTTPS
    docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build

Откройте https://localhost. Caddy выпускает сертификат своим локальным центром, поэтому браузер сначала покажет предупреждение.
Корневой сертификат: `docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .` (его нужно добавить в доверенные на ПК пользователей, в домене — через GPO).
Для реального сервера задайте `OOT_HOST` (например, `oot.example.local`). Если порты 80/443 заняты, используйте `OOT_HTTP_PORT` и `OOT_HTTPS_PORT`.

## Тесты
    pip install httpx
    python -m unittest -v test_core test_web test_web2 test_gmp test_gmp2
