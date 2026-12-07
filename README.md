# OOT Web 1.0 — оценка трендов (критерии 6/14/15 точек, ±3σ)

Расчёт X-карты и критериев СТБ 1505-2015 (6 / 14 / 15 точек, выход за ±3σ), версии данных, электронные подписи, журнал аудита.

## Запуск на Ubuntu
    docker compose up -d --build
    docker compose exec oot python manage.py add-user ivanov --role editor --full-name "Иванов Иван Иванович"
    docker compose exec oot python manage.py add-user petrov --role approver --full-name "Петров Пётр Петрович"
    docker compose exec oot python manage.py add-user admin1 --role admin --full-name "Администратор"
Откройте http://СЕРВЕР:8000 (в эксплуатации — только через HTTPS: `docker-compose.https.yml`, `OOT_COOKIE_SECURE=1`, `OOT_TRUST_PROXY=1`). Временный пароль нужно сменить при первом входе (от 10 символов, 3 вида символов).

Роли: `viewer` (просмотр), `editor` (ввод, сохранение, подпись «Выполнил»), `approver` (подпись «Согласовал», журнал), `admin` (пользователи, журнал, проверки).

## Администрирование
    manage.py list-users | set-user | unlock | set-password
    manage.py backup | verify-backup <файл>        # копия + SHA-256
    manage.py verify-audit | verify-data           # целостность журнала, версий, подписей
    manage.py verify-install                       # файлы ПО против MANIFEST.sha256
    manage.py check-report <файл.html>             # подлинность отчёта по журналу
    manage.py import-db <старая БД>                # импорт; повтор безопасен
Параметры: `OOT_IDLE_MIN` (тайм-аут бездействия, 30), `OOT_PWD_MAX_DAYS` (срок пароля, 90).

## Тесты и протокол OQ
    pip install httpx
    py run_oq.py        # 70 автотестов + проверка манифеста
После изменения кода: `py manifest.py generate`, пересборка образа, повторный `py run_oq.py`.

## Ограничения
- Защита данных **обнаруживающая**: владелец файла БД может пересчитать хеши. Ограничьте доступ к серверу и храните хеш последней записи журнала отдельно.
- Статус электронной подписи, архивирование, HTTPS, NTP — решения и процедуры предприятия.
- Открытое отклонение DEV-001: диапазон серии «6 точек» на эталонном примере (3–9 против 4–9 в Statistica) — решение за предприятием после сравнения со Statistica.

## Перенос тестовой БД из настольной версии
    docker compose cp "oot.sqlite3" oot:/tmp/old.sqlite3
    docker compose exec oot python manage.py import-db /tmp/old.sqlite3
Повторный импорт того же файла безопасен: уже перенесённые наборы пропускаются. Исходный файл не меняется.

## Прочее
    docker compose exec oot python manage.py list-users
    docker compose exec oot python manage.py set-password ivanov
    docker compose exec oot python manage.py backup                     # копия в /data/backups
    docker compose logs -f oot

## Ограничения шага 1
- Без HTTPS пароли идут по сети открытым текстом. Для реального использования поставьте перед сервисом HTTPS (nginx/Caddy) и задайте OOT_COOKIE_SECURE=1.
- Нет HTML-отчёта, журнала действий и электронных подписей. Автор каждой версии записывается.
- Проверка конфликта версий: если набор изменил другой пользователь, будет предупреждение.

## Тесты (без Docker)
    pip install httpx
    python -m unittest -v test_web
