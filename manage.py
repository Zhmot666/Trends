import argparse, csv, getpass, os, sys
from datetime import datetime
from pathlib import Path
import oot_db
from oot_core import InputError, APP_VERSION


def ask_password(args, label='Пароль'):
    if args.password:
        return args.password
    pw = getpass.getpass(f'{label} (не менее {oot_db.PWD_MIN_LEN} символов, 3 вида символов): ')
    if getpass.getpass('Повторите пароль: ') != pw:
        raise InputError('Пароли не совпадают.')
    return pw


def main():
    data = os.environ.get('OOT_DATA', 'data')
    p = argparse.ArgumentParser(description=f'Управление OOT Web {APP_VERSION}')
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add-user'); a.add_argument('username'); a.add_argument('--role', default='editor', choices=list(oot_db.ROLES))
    a.add_argument('--full-name', default=''); a.add_argument('--password'); a.add_argument('--permanent', action='store_true', help='не требовать смены пароля при первом входе')
    a = sub.add_parser('set-password'); a.add_argument('username'); a.add_argument('--password'); a.add_argument('--permanent', action='store_true')
    a = sub.add_parser('set-user'); a.add_argument('username'); a.add_argument('--role', choices=list(oot_db.ROLES)); a.add_argument('--full-name')
    a.add_argument('--active', choices=['yes', 'no'])
    a = sub.add_parser('unlock'); a.add_argument('username')
    sub.add_parser('list-users')
    a = sub.add_parser('import-db'); a.add_argument('path')
    a = sub.add_parser('backup'); a.add_argument('target', nargs='?')
    a = sub.add_parser('verify-backup'); a.add_argument('path')
    a = sub.add_parser('audit'); a.add_argument('--limit', type=int, default=50); a.add_argument('--csv')
    sub.add_parser('verify-audit')
    sub.add_parser('verify-data')
    a = sub.add_parser('check-report'); a.add_argument('path')
    sub.add_parser('version')
    sub.add_parser('verify-install')
    args = p.parse_args()
    try:
        if args.cmd == 'version':
            print(f'OOT Web {APP_VERSION}; схема БД {oot_db.SCHEMA_VERSION}'); return
        if args.cmd == 'verify-install':
            import manifest
            problems, n = manifest.verify(Path(__file__).resolve().parent)
            if problems:
                for x in problems: print('НАРУШЕНИЕ:', x)
                sys.exit(2)
            print(f'Установка подтверждена: {n} файлов совпадают с манифестом.'); return
        oot_db.init_db(data)
        if args.cmd == 'add-user':
            oot_db.add_user(data, args.username, ask_password(args), args.role, args.full_name, not args.permanent)
            print('Готово.' + ('' if args.permanent else ' Пользователь должен сменить пароль при первом входе.'))
        elif args.cmd == 'set-password':
            oot_db.set_password(data, args.username, ask_password(args, 'Новый пароль'), not args.permanent)
            print('Готово. Все сессии пользователя завершены.')
        elif args.cmd == 'set-user':
            oot_db.update_user(data, args.username, args.role, args.full_name, None if args.active is None else args.active == 'yes')
            print('Готово.')
        elif args.cmd == 'unlock':
            oot_db.unlock_user(data, args.username); print('Готово.')
        elif args.cmd == 'list-users':
            for u, role, active, created, fn, must, locked, pwd in oot_db.list_users(data):
                flags = ('активен' if active else 'отключён') + ('; смена пароля' if must else '') + ('; заблокирован до ' + locked if oot_db.is_locked(locked) else '')
                print(f'{u}\t{role}\t{fn}\t{flags}\t{created}')
        elif args.cmd == 'import-db':
            added, skipped, revs = oot_db.import_db(data, args.path)
            print(f'Добавлено наборов: {added}, версий: {revs}. Пропущено (уже импортированы): {skipped}.')
        elif args.cmd == 'backup':
            target = args.target or str(Path(data) / 'backups' / ('oot_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.sqlite3'))
            digest = oot_db.backup_db(data, target)
            print('Копия:', target); print('SHA-256:', digest, '(записан в', target + '.sha256)')
        elif args.cmd == 'verify-backup':
            if oot_db.verify_backup(args.path): print('Копия цела: SHA-256 совпадает, integrity_check = ok.')
            else: print('НАРУШЕНИЕ: копия повреждена или изменена.'); sys.exit(2)
        elif args.cmd == 'audit':
            rows = oot_db.audit_rows(data, args.limit)
            if args.csv:
                with open(args.csv, 'w', newline='', encoding='utf-8-sig') as f:
                    w = csv.writer(f, delimiter=';'); w.writerow(['id', 'ts_utc', 'username', 'ip', 'action', 'detail']); w.writerows(rows)
                print('Записано строк:', len(rows), '->', args.csv)
            else:
                for r in reversed(rows): print('\t'.join(str(x) for x in r))
        elif args.cmd == 'verify-audit':
            ok, n, bad, last = oot_db.verify_audit(data)
            if ok: print(f'Журнал цел. Записей: {n}. Последний хеш: {last or "-"}')
            else: print(f'НАРУШЕНИЕ: цепочка хешей нарушена на записи ID {bad} (проверено до неё: {n}).'); sys.exit(2)
        elif args.cmd == 'verify-data':
            problems, st = oot_db.verify_data(data)
            print(f'Проверено: записей журнала {st["audit_entries"]}, версий {st["revisions"]}, подписей {st["signatures"]}.')
            if problems:
                for x in problems: print('НАРУШЕНИЕ:', x)
                sys.exit(2)
            print('Целостность подтверждена: журнал, структура БД, контрольные суммы версий и подписи в порядке.')
        elif args.cmd == 'check-report':
            digest, rows = oot_db.find_report_hash(data, args.path)
            print('SHA-256 файла:', digest)
            if rows:
                for i, ts, u, d in rows: print(f'Подлинный: сформирован {ts} пользователем {u} (запись журнала {i}): {d}')
            else:
                print('НЕ НАЙДЕН в журнале: файл изменён или сформирован не этой системой.'); sys.exit(2)
    except InputError as e:
        print('Ошибка:', e); sys.exit(1)


if __name__ == '__main__':
    main()
