# OOT Web 1.1 — оценка трендов

Расчёт X-карты и критериев СТБ 1505-2015 (6 / 14 / 15 точек, выход за ±3σ), версии данных, электронные подписи, журнал аудита.

Интерфейс: вход, рабочий стол с таблицей данных и картой, импорт и вставка из Excel, исключение отдельных точек из расчёта с обоснованием, сохранение версий, подписи, HTML-протокол, журнал и управление пользователями.

Электронный протокол используется вместо бумажной формы Приложения 1 СОП МИК 097. СОП МИК 097 в открытый репозиторий не публикуется.

## Запуск на Ubuntu
    docker compose up -d --build
    docker compose exec oot python manage.py add-user ivanov --role editor --full-name "Иванов Иван Иванович"
    docker compose exec oot python manage.py add-user petrov --role approver --full-name "Петров Пётр Петрович"
    docker compose exec oot python manage.py add-user admin1 --role admin --full-name "Администратор"

Откройте http://СЕРВЕР:8000. В эксплуатации используйте только HTTPS: `docker-compose.https.yml`, `OOT_COOKIE_SECURE=1`, `OOT_TRUST_PROXY=1`. Порт хоста задаётся переменной `OOT_PORT` (по умолчанию 8000). Для HTTPS доступны `OOT_HTTP_PORT` и `OOT_HTTPS_PORT`.

Временный пароль нужно сменить при первом входе (от 10 символов, 3 вида символов).

Роли: `viewer` (просмотр), `editor` (ввод, сохранение, подпись «Выполнил»), `approver` (подпись «Согласовал», журнал), `admin` (пользователи, журнал, проверки).

Быстрый деплой на Ubuntu: `bash deploy.sh`. Для HTTPS задайте `OOT_HOST`.

## Запуск на Windows без Docker
    pip install waitress
    py -m waitress --listen=127.0.0.1:8000 --call oot_web:create_default_app
    py manage.py add-user ivanov --role editor --full-name "Иванов Иван Иванович"

Откройте http://127.0.0.1:8000. Данные по умолчанию пишутся в каталог `data/`.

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
    py run_oq.py        # 72 автотеста + проверка манифеста
После изменения кода: `py manifest.py generate`, пересборка образа, повторный `py run_oq.py`.

## Правила расчёта
- Если 6 или более подряд идущих точек строго возрастают или убывают, в протокол записывается вся непрерывная серия.
- Точку можно снять с расчёта, не удаляя её из таблицы. Для этого обязательно обоснование; оно сохраняется в версии и в журнале.
- После исключения в расчёте должно остаться 6–30 значений.

## Ограничения
- Защита данных обнаруживающая: владелец файла БД может пересчитать хеши. Ограничьте доступ к серверу и храните хеш последней записи журнала отдельно.
- Юридическая равнозначность электронной подписи закрывается внутренним документом предприятия: ____________________.
- Срок и место архивирования записей — по регламенту по РК: ____________________.
- Без HTTPS пароли идут по сети открытым текстом.
- Валидация системы не завершена: IQ, ручная часть OQ и PQ выполняет предприятие.

## Документация
Проекты СОП по эксплуатации и валидационного пакета: `Docs/Validation/`. IQ и PQ оставлены шаблонами до выполнения на площадке.

## Перенос тестовой БД из настольной версии
    docker compose cp "oot.sqlite3" oot:/tmp/old.sqlite3
    docker compose exec oot python manage.py import-db /tmp/old.sqlite3

Повторный импорт того же файла безопасен: уже перенесённые наборы пропускаются. Исходный файл не меняется.

## Прочее
    docker compose exec oot python manage.py list-users
    docker compose exec oot python manage.py set-password ivanov
    docker compose exec oot python manage.py backup                     # копия в /data/backups
    docker compose logs -f oot
