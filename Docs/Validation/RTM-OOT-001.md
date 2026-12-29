# RTM-OOT-001 — Матрица прослеживаемости

Версия 0.2 (ПРОЕКТ), 2026-12-29. URS → функция/модуль (FS) → испытание. «A» — автотест (выполнен разработчиком, предварительно), «M» — ручное испытание (не выполнено), «P» — процедура.

| URS | Реализация | Испытание | Тип | Статус |
|---|---|---|---|---|
| CALC-01 | `oot_core.analyze`, `D2` | OQ-CALC-01, 02, 05, 09; PQ-01…07 | A, M | A выполнен; PQ — нет |
| CALC-02, 03, 04 | `oot_core.analyze` | OQ-CALC-02, 03, 05, 06; PQ-02, 06 | A, M | A выполнен; DEV-001 закрыто: сообщается вся серия 3–9 |
| CALC-05 | `oot_core.analyze` (hits «За пределами ±3σ») | OQ-CALC-05, 07 | A | выполнен |
| CALC-06 | `analyze`, `run_analysis` | OQ-CALC-04; test_web analyze_window | A | выполнен |
| CALC-07 | окно строк и исключение отдельных точек с обоснованием | test_web exclude/save_excluded; OQ-UI-16 | A, M | A выполнен; ручная часть — нет |
| CALC-08 | `merge_hits`, UI-события | OQ-CALC-02; OQ-UI-03 | A, M | A выполнен |
| CALC-09 | `analyze` (bad) | OQ-CALC-07 | A | выполнен |
| CALC-10 | `oot_core.number`, `parse_text` | OQ-CALC-08 | A | выполнен |
| DAT-01 | `parse_text`, UI импорта | test_web parse; OQ-UI-03 | A, M | A выполнен |
| DAT-02 | `Store.save`, триггеры | OQ-INT-03; OQ-VER-01 | A | выполнен |
| DAT-03 | `oot_db.import_db` | test_web import (×2) | A | выполнен |
| REP-01 | `oot_report.build_report` | test_web2 report_*; OQ-UI-09, 15 | A, M | A выполнен |
| REP-02 | `oot_web.report` | OQ-INT-01; OQ-SIG-01; OQ-UI-10 | A, M | A выполнен |
| REP-03 | `find_report_hash`, `manage.py check-report` | OQ-REP-01 | A | выполнен |
| GMP-01 | `oot_web.require`, роли | OQ-ACC-01, 02; test_web roles | A, M | A выполнен |
| GMP-02 | `oot_db.validate_password`, `register_failure`, `_set_password` | OQ-PWD-01…04; OQ-ACC-04 | A | выполнен |
| GMP-03 | `oot_web.current_user`, `gmp.js` | OQ-SES-01…03; OQ-UI-11 | A, M | A выполнен |
| GMP-04 | `oot_db.audit`, `verify_audit`, триггеры | test_web2 chain_*; OQ-INT-03; OQ-UI-12 | A, M | A выполнен |
| GMP-05 | `oot_web.save` (reason), исключение точки, версии | OQ-VER-01; OQ-EXC-01, 02; OQ-UI-05, 16 | A, M | A выполнен |
| GMP-06 | `oot_web.sign`, `signatures` | OQ-SIG-01…06; OQ-UI-06…09 | A, M | A выполнен |
| GMP-07 | `oot_web.sign` | OQ-SIG-03, 04; OQ-UI-07 | A, M | A выполнен |
| GMP-08 | `revision_hash`, `verify_data` | OQ-INT-01, 02, 04 | A | выполнен |
| GMP-09 | `backup_db`, `verify_backup` | OQ-BAK-01; IQ-REC | A, M | A выполнен; IQ-REC — нет |
| GMP-10 | `manifest.py`, `APP_VERSION` в версиях и отчёте | IQ-SW-01…03; OQ-CALC-09 | A, M | IQ — нет |
| GMP-11 | UTC в `now_utc`; NTP | IQ-TIME | P, M | нет |
| GMP-12 | `Store.save(extra=…)` | OQ-VER-02 | A | выполнен |
| GMP-13 | `oot_db._migrate` | OQ-MIG-01 | A | выполнен |
| GMP-14 | `update_user` | OQ-ACC-03; OQ-UI-14 | A, M | A выполнен |
| SEC-01 | экранирование, CSP, заголовок CSRF | test_web csrf, static; test_web2 escapes | A | выполнен |
| SEC-02 | cookie, хеш токена | test_web cookie_flags; OQ-SES-03; test_web2 secure_cookie | A | выполнен |
| SEC-03 | HTTPS | IQ-NET-01 | M | нет |
| OPS-01…04 | SOP-OOT-WEB; обучение; внутренний документ об ЭП; архивирование по РК | — | P | нет |

Непокрытые автотестами требования: SEC-03, GMP-11, OPS-*. Они закрываются IQ, PQ и процедурами.
