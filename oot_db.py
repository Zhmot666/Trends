"""Слой данных OOT Web 1.0: схема, журнал аудита, пользователи, пароли, целостность данных, подписи."""
import os, json, hashlib, hmac, re, sqlite3, getpass
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from oot_core import InputError, APP_VERSION
from oot_storage import Store

SCHEMA_VERSION = 4
ROLES = ('viewer', 'editor', 'approver', 'admin')
SIGN_ROLE = {'performed': 'editor', 'approved': 'approver'}
MEANING_RU = {'performed': 'Выполнил (исполнитель)', 'approved': 'Согласовал'}
PWD_MIN_LEN = 10
PWD_MAX_DAYS = int(os.environ.get('OOT_PWD_MAX_DAYS', '90'))
PWD_HISTORY = 5
LOCK_AFTER = 5
LOCK_MINUTES = 15
LEGACY_REASON = 'Версия создана до внедрения контроля целостности (базовая линия при миграции)'
IMPORT_REASON = 'Импорт из внешней БД'

USERS_DDL = """CREATE TABLE users(
 id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, pass_hash TEXT NOT NULL,
 role TEXT NOT NULL DEFAULT 'editor' CHECK(role IN ('viewer','editor','approver','admin')),
 active INTEGER NOT NULL DEFAULT 1, created_utc TEXT NOT NULL,
 full_name TEXT NOT NULL DEFAULT '', pwd_changed_utc TEXT NOT NULL DEFAULT '', must_change INTEGER NOT NULL DEFAULT 0,
 failed_count INTEGER NOT NULL DEFAULT 0, locked_until TEXT NOT NULL DEFAULT '')"""

BASE_SCHEMA = USERS_DDL.replace('CREATE TABLE users', 'CREATE TABLE IF NOT EXISTS users') + """;
CREATE TABLE IF NOT EXISTS revision_meta(
 revision_id INTEGER PRIMARY KEY REFERENCES revisions(id), saved_by TEXT NOT NULL,
 reason TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', data_hash TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS imported(src_key TEXT PRIMARY KEY, dataset_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log(
 id INTEGER PRIMARY KEY, ts_utc TEXT NOT NULL, username TEXT NOT NULL, ip TEXT NOT NULL,
 action TEXT NOT NULL, detail TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS signatures(
 id INTEGER PRIMARY KEY, revision_id INTEGER NOT NULL REFERENCES revisions(id),
 meaning TEXT NOT NULL CHECK(meaning IN ('performed','approved')),
 username TEXT NOT NULL, full_name TEXT NOT NULL, signed_utc TEXT NOT NULL,
 data_hash TEXT NOT NULL, comment TEXT NOT NULL, sig_hash TEXT NOT NULL, UNIQUE(revision_id, meaning));
CREATE TABLE IF NOT EXISTS sessions(
 token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, created_ts REAL NOT NULL, last_ts REAL NOT NULL, ip TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS password_history(
 id INTEGER PRIMARY KEY, username TEXT NOT NULL, pass_hash TEXT NOT NULL, changed_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

TRIGGERS = ("CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END;"
            "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END;"
            + ''.join(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is immutable'); END;"
                      f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is immutable'); END;"
                      for t in ('datasets', 'revisions', 'observations', 'revision_meta', 'signatures')))


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def db_path(data_dir):
    return Path(data_dir) / 'oot.sqlite3'


@contextmanager
def txn(conn):
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


@contextmanager
def open_store(data_dir):
    s = Store(db_path(data_dir))
    try:
        yield s
    finally:
        s.close()


def cli_actor():
    try:
        return 'cli:' + getpass.getuser()
    except Exception:
        return 'cli'


# ---------- журнал аудита ----------
def _audit_hash(prev, ts, user, ip, action, detail):
    return hashlib.sha256(json.dumps([prev, ts, user, ip, action, detail], ensure_ascii=False).encode('utf-8')).hexdigest()


def audit(conn, username, ip, action, detail=''):
    began = False
    if not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE'); began = True
    try:
        row = conn.execute('SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1').fetchone()
        prev = row[0] if row else ''
        ts, detail, username, ip = now_utc(), str(detail)[:1000], str(username)[:64], str(ip)[:64]
        conn.execute('INSERT INTO audit_log(ts_utc,username,ip,action,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?)',
                     (ts, username, ip, action, detail, prev, _audit_hash(prev, ts, username, ip, action, detail)))
        if began: conn.commit()
    except Exception:
        if began: conn.rollback()
        raise


def verify_audit(data_dir):
    prev, n, last = '', 0, ''
    with open_store(data_dir) as s:
        for i, ts, u, ip, a, d, ph, h in s.conn.execute('SELECT id,ts_utc,username,ip,action,detail,prev_hash,hash FROM audit_log ORDER BY id'):
            if ph != prev or h != _audit_hash(prev, ts, u, ip, a, d):
                return False, n, i, last
            prev = last = h; n += 1
    return True, n, None, last


def audit_rows(data_dir, limit=50):
    with open_store(data_dir) as s:
        return s.conn.execute('SELECT id,ts_utc,username,ip,action,detail FROM audit_log ORDER BY id DESC LIMIT ?', (limit,)).fetchall()


# ---------- целостность версий и подписей ----------
def revision_hash(conn, rid, saved_by, reason, source):
    """SHA-256 канонического представления версии: все параметры, все наблюдения и метаданные записи."""
    r = conn.execute('SELECT d.name,r.dataset_id,r.seq,r.saved_utc,r.title,r.unit,r.method,r.lower_limit,r.upper_limit,r.window_from,r.window_to,r.app_version '
                     'FROM revisions r JOIN datasets d ON d.id=r.dataset_id WHERE r.id=?', (rid,)).fetchone()
    cols = [x[1] for x in conn.execute('PRAGMA table_info(observations)')]
    if 'excluded' in cols:
        raw = conn.execute('SELECT label,value,excluded,exclude_reason FROM observations WHERE revision_id=? ORDER BY position', (rid,)).fetchall()
    else:
        raw = [(l, v, 0, '') for l, v in conn.execute('SELECT label,value FROM observations WHERE revision_id=? ORDER BY position', (rid,))]
    if any(int(ex) for _, _, ex, _ in raw):
        rows = [[l, v, int(ex), rs] for l, v, ex, rs in raw]
        doc = {'v': 2, 'revision': list(r), 'saved_by': saved_by, 'reason': reason, 'source': source, 'rows': rows}
    else:
        rows = [[l, v] for l, v, _, _ in raw]
        doc = {'v': 1, 'revision': list(r), 'saved_by': saved_by, 'reason': reason, 'source': source, 'rows': rows}
    return sha256_hex(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8'))


def sig_hash(rid, meaning, username, full_name, signed_utc, data_hash, comment):
    return sha256_hex(json.dumps([rid, meaning, username, full_name, signed_utc, data_hash, comment], ensure_ascii=False).encode('utf-8'))


def load_revision_full(s, rid):
    d = s.load(rid)
    c = s.conn
    base = c.execute('SELECT saved_utc,app_version FROM revisions WHERE id=?', (rid,)).fetchone()
    m = c.execute('SELECT saved_by,reason,source,data_hash FROM revision_meta WHERE revision_id=?', (rid,)).fetchone()
    saved_by, reason, source, stored = m if m else ('', '', '', '')
    calc = revision_hash(c, rid, saved_by, reason, source) if m else ''
    d.update(id=rid, saved_utc=base[0], app_version=base[1], saved_by=saved_by, reason=reason, source=source, data_hash=stored,
             integrity_ok=bool(m) and bool(stored) and calc == stored,
             latest_seq=c.execute('SELECT MAX(seq) FROM revisions WHERE dataset_id=?', (d['dataset_id'],)).fetchone()[0])
    sigs = []
    for meaning, u, fn, ts, dh, com, sh in c.execute('SELECT meaning,username,full_name,signed_utc,data_hash,comment,sig_hash FROM signatures WHERE revision_id=? ORDER BY id', (rid,)):
        sigs.append({'meaning': meaning, 'username': u, 'full_name': fn, 'signed_utc': ts, 'data_hash': dh, 'comment': com,
                     'valid': sh == sig_hash(rid, meaning, u, fn, ts, dh, com) and dh == stored and calc == stored})
    d['signatures'] = sigs
    return d


def verify_data(data_dir):
    """Полная проверка: журнал, структура БД, хеши всех версий, подписи. Возвращает (список проблем, статистика)."""
    problems = []
    ok, n, bad, last = verify_audit(data_dir)
    if not ok:
        problems.append(f'Журнал аудита: цепочка хешей нарушена на записи ID {bad}.')
    nrev = nsig = 0
    with open_store(data_dir) as s:
        c = s.conn
        res = c.execute('PRAGMA integrity_check').fetchall()
        if res != [('ok',)]:
            problems.append('SQLite integrity_check: ' + '; '.join(str(r[0]) for r in res[:5]))
        for r in c.execute('PRAGMA foreign_key_check').fetchall()[:5]:
            problems.append('Нарушение внешнего ключа: ' + str(tuple(r)))
        meta = {}
        for rid, did, seq in c.execute('SELECT id,dataset_id,seq FROM revisions ORDER BY id').fetchall():
            nrev += 1
            m = c.execute('SELECT saved_by,reason,source,data_hash FROM revision_meta WHERE revision_id=?', (rid,)).fetchone()
            if not m or not m[3]:
                problems.append(f'Версия {rid} (набор {did}, v{seq}): нет метаданных или контрольной суммы.')
                continue
            meta[rid] = m[3]
            if revision_hash(c, rid, m[0], m[1], m[2]) != m[3]:
                problems.append(f'Версия {rid} (набор {did}, v{seq}): контрольная сумма данных не совпадает — данные изменены вне приложения.')
        for sid, rid, meaning, u, fn, ts, dh, com, sh in c.execute('SELECT id,revision_id,meaning,username,full_name,signed_utc,data_hash,comment,sig_hash FROM signatures ORDER BY id').fetchall():
            nsig += 1
            if sh != sig_hash(rid, meaning, u, fn, ts, dh, com):
                problems.append(f'Подпись {sid}: нарушена собственная контрольная сумма подписи.')
            if dh != meta.get(rid):
                problems.append(f'Подпись {sid}: данные версии {rid} изменены после подписания.')
    return problems, {'audit_entries': n, 'revisions': nrev, 'signatures': nsig, 'last_hash': last}


# ---------- схема и миграция ----------
def _cols(conn, table):
    return [r[1] for r in conn.execute(f'PRAGMA table_info({table})')]


def _migrate(c):
    row = c.execute("SELECT value FROM meta WHERE key='app_schema'").fetchone()
    ver = int(row[0]) if row else 0
    if ver >= SCHEMA_VERSION:
        return
    baseline = 0
    with txn(c):
        if 'full_name' not in _cols(c, 'users'):
            c.execute('ALTER TABLE users RENAME TO users_old')
            c.execute(USERS_DDL)
            c.execute('INSERT INTO users(id,username,pass_hash,role,active,created_utc,pwd_changed_utc,must_change) '
                      'SELECT id,username,pass_hash,role,active,created_utc,created_utc,1 FROM users_old')
            c.execute('DROP TABLE users_old')
        for col in ('reason', 'source', 'data_hash'):
            if col not in _cols(c, 'revision_meta'):
                c.execute(f"ALTER TABLE revision_meta ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        if 'excluded' not in _cols(c, 'observations'):
            c.execute("ALTER TABLE observations ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0")
            c.execute("ALTER TABLE observations ADD COLUMN exclude_reason TEXT NOT NULL DEFAULT ''")
        for (rid,) in c.execute('SELECT r.id FROM revisions r LEFT JOIN revision_meta m ON m.revision_id=r.id '
                                "WHERE m.revision_id IS NULL OR m.data_hash=''").fetchall():
            m = c.execute('SELECT saved_by,reason,source FROM revision_meta WHERE revision_id=?', (rid,)).fetchone()
            saved_by, reason, source = (m[0], m[1] or LEGACY_REASON, m[2]) if m else ('unknown (legacy)', LEGACY_REASON, '')
            h = revision_hash(c, rid, saved_by, reason, source)
            if m:
                c.execute('UPDATE revision_meta SET reason=?,data_hash=? WHERE revision_id=?', (reason, h, rid))
            else:
                c.execute('INSERT INTO revision_meta(revision_id,saved_by,reason,source,data_hash) VALUES(?,?,?,?,?)', (rid, saved_by, reason, source, h))
            baseline += 1
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('app_schema',?)", (str(SCHEMA_VERSION),))
        audit(c, 'system', '', 'schema_migrate', f'from={ver} to={SCHEMA_VERSION} app={APP_VERSION} baseline_revisions={baseline}')


def init_db(data_dir):
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    s = Store(db_path(data_dir))
    try:
        s.conn.executescript(BASE_SCHEMA)
        _migrate(s.conn)
        s.conn.executescript(TRIGGERS)
        s.conn.execute('PRAGMA journal_mode=WAL')
        s.conn.commit()
    finally:
        s.close()


# ---------- пароли и пользователи ----------
def hash_password(pw):
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode('utf-8'), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return 'scrypt$' + salt.hex() + '$' + h.hex()


def check_password(pw, stored):
    try:
        kind, salt, h = stored.split('$')
        calc = hashlib.scrypt(pw.encode('utf-8'), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return kind == 'scrypt' and hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


DUMMY_HASH = hash_password('dummy-password-for-timing')


def validate_password(pw, username=''):
    if len(pw) < PWD_MIN_LEN:
        raise InputError(f'Пароль должен быть не короче {PWD_MIN_LEN} символов.')
    kinds = sum(bool(re.search(p, pw)) for p in (r'[a-zа-яё]', r'[A-ZА-ЯЁ]', r'\d', r'[^\w\s]|_'))
    if kinds < 3:
        raise InputError('Пароль должен содержать символы не менее чем трёх видов: строчные, прописные, цифры, спецсимволы.')
    if username and username.lower() in pw.lower():
        raise InputError('Пароль не должен содержать логин.')


def password_expired(pwd_changed_utc):
    if not pwd_changed_utc or PWD_MAX_DAYS <= 0:
        return False
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(pwd_changed_utc) > timedelta(days=PWD_MAX_DAYS)
    except ValueError:
        return True


def _set_password(conn, username, new_pw, must_change, actor, ip, action, keep_token=None):
    row = conn.execute('SELECT pass_hash FROM users WHERE username=?', (username,)).fetchone()
    if not row:
        raise InputError('Пользователь не найден.')
    validate_password(new_pw, username)
    old = [row[0]] + [r[0] for r in conn.execute('SELECT pass_hash FROM password_history WHERE username=? ORDER BY id DESC LIMIT ?', (username, PWD_HISTORY))]
    if any(check_password(new_pw, h) for h in old):
        raise InputError(f'Пароль уже использовался ранее (запрещено повторять последние {PWD_HISTORY}).')
    h, now = hash_password(new_pw), now_utc()
    with txn(conn):
        conn.execute("UPDATE users SET pass_hash=?,pwd_changed_utc=?,must_change=?,failed_count=0,locked_until='' WHERE username=?", (h, now, int(must_change), username))
        conn.execute('INSERT INTO password_history(username,pass_hash,changed_utc) VALUES(?,?,?)', (username, h, now))
        conn.execute('DELETE FROM sessions WHERE username=? AND token_hash IS NOT ?', (username, keep_token))
        audit(conn, actor, ip, action, f'{username} temporary={int(must_change)}')


def add_user(data_dir, username, password, role='editor', full_name='', temporary=True, actor=None):
    username = username.strip()
    if not re.fullmatch(r'[\w.\-@]{2,64}', username):
        raise InputError('Логин: 2–64 символа (буквы, цифры, . _ - @).')
    if role not in ROLES:
        raise InputError('Роль: ' + ', '.join(ROLES) + '.')
    full_name = full_name.strip()[:120]
    if role in ('editor', 'approver') and not full_name:
        raise InputError('Для ролей editor и approver обязательно ФИО: оно фиксируется в электронной подписи.')
    validate_password(password, username)
    h, now = hash_password(password), now_utc()
    with open_store(data_dir) as s:
        try:
            with txn(s.conn):
                s.conn.execute('INSERT INTO users(username,pass_hash,role,created_utc,full_name,pwd_changed_utc,must_change) VALUES(?,?,?,?,?,?,?)',
                               (username, h, role, now, full_name, now, int(temporary)))
                s.conn.execute('INSERT INTO password_history(username,pass_hash,changed_utc) VALUES(?,?,?)', (username, h, now))
                audit(s.conn, actor or cli_actor(), '', 'user_add', f'{username}:{role}:{full_name}')
        except sqlite3.IntegrityError:
            raise InputError('Пользователь уже существует.')


def set_password(data_dir, username, password, temporary=True, actor=None, ip=''):
    with open_store(data_dir) as s:
        _set_password(s.conn, username, password, temporary, actor or cli_actor(), ip, 'password_set')


def change_own_password(data_dir, username, old_pw, new_pw, ip, keep_token=None):
    with open_store(data_dir) as s:
        row = s.conn.execute('SELECT pass_hash FROM users WHERE username=? AND active=1', (username,)).fetchone()
        if not row or not check_password(old_pw, row[0]):
            with txn(s.conn):
                audit(s.conn, username, ip, 'password_change_fail', 'неверный текущий пароль')
            raise InputError('Текущий пароль указан неверно.')
        _set_password(s.conn, username, new_pw, False, username, ip, 'password_change', keep_token)



def update_user(data_dir, username, role=None, full_name=None, active=None, actor=None, ip=''):
    with open_store(data_dir) as s:
        c = s.conn
        row = c.execute('SELECT role,full_name,active FROM users WHERE username=?', (username,)).fetchone()
        if not row:
            raise InputError('Пользователь не найден.')
        if role is not None and role not in ROLES:
            raise InputError('Роль: ' + ', '.join(ROLES) + '.')
        nrole = role if role is not None else row[0]
        nname = full_name.strip()[:120] if full_name is not None else row[1]
        nactive = int(active) if active is not None else row[2]
        if nrole in ('editor', 'approver') and not nname:
            raise InputError('Для ролей editor и approver обязательно ФИО.')
        if (row[0] == 'admin' and row[2]) and (nrole != 'admin' or not nactive):
            if c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND username<>?", (username,)).fetchone()[0] == 0:
                raise InputError('Нельзя лишить прав или отключить последнего активного администратора.')
        with txn(c):
            c.execute('UPDATE users SET role=?,full_name=?,active=? WHERE username=?', (nrole, nname, nactive, username))
            if (nrole, nactive) != (row[0], row[2]):
                c.execute('DELETE FROM sessions WHERE username=?', (username,))
            audit(c, actor or cli_actor(), ip, 'user_update', f'{username}: role {row[0]}->{nrole}; name "{row[1]}"->"{nname}"; active {row[2]}->{nactive}')


def unlock_user(data_dir, username, actor=None, ip=''):
    with open_store(data_dir) as s:
        with txn(s.conn):
            n = s.conn.execute("UPDATE users SET failed_count=0,locked_until='' WHERE username=?", (username,)).rowcount
            if n:
                audit(s.conn, actor or cli_actor(), ip, 'user_unlock', username)
    if not n:
        raise InputError('Пользователь не найден.')


def list_users(data_dir):
    with open_store(data_dir) as s:
        return s.conn.execute('SELECT username,role,active,created_utc,full_name,must_change,locked_until,pwd_changed_utc FROM users ORDER BY id').fetchall()


def register_failure(conn, username, ip):
    """Учитывает неудачную проверку пароля; после LOCK_AFTER подряд блокирует учётную запись на LOCK_MINUTES."""
    row = conn.execute('SELECT failed_count FROM users WHERE username=?', (username,)).fetchone()
    if not row:
        return
    n = row[0] + 1
    with txn(conn):
        if n >= LOCK_AFTER:
            until = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec='seconds')
            conn.execute('UPDATE users SET failed_count=0,locked_until=? WHERE username=?', (until, username))
            audit(conn, '-', ip, 'account_locked', f'user={username} до {until}')
        else:
            conn.execute('UPDATE users SET failed_count=? WHERE username=?', (n, username))


def is_locked(locked_until):
    try:
        return bool(locked_until) and datetime.fromisoformat(locked_until) > datetime.now(timezone.utc)
    except ValueError:
        return True



# ---------- импорт, резервные копии ----------
def import_db(data_dir, src_path):
    import tempfile
    src_path = Path(src_path).resolve()
    if not src_path.is_file():
        raise InputError('Файл не найден: ' + str(src_path))
    init_db(data_dir)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / 'src.sqlite3'
        src = sqlite3.connect(src_path.as_uri() + '?mode=ro', uri=True)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close(); src.close()
        source = Store(tmp)
        try:
            datasets = source.conn.execute('SELECT id,name,created_utc FROM datasets ORDER BY id').fetchall()
            added = skipped = revs = 0
            with open_store(data_dir) as t:
                c = t.conn
                for did, name, created in datasets:
                    key = f'{did}|{name}|{created}'
                    if c.execute('SELECT 1 FROM imported WHERE src_key=?', (key,)).fetchone():
                        skipped += 1; continue
                    with txn(c):
                        new_id = c.execute('INSERT INTO datasets(name,created_utc) VALUES(?,?)', (name, created)).lastrowid
                        k = 0
                        for r in source.conn.execute('SELECT id,seq,saved_utc,title,unit,method,lower_limit,upper_limit,app_version,window_from,window_to FROM revisions WHERE dataset_id=? ORDER BY seq', (did,)).fetchall():
                            rid = c.execute('INSERT INTO revisions(dataset_id,seq,saved_utc,title,unit,method,lower_limit,upper_limit,app_version,window_from,window_to) VALUES(?,?,?,?,?,?,?,?,?,?,?)', (new_id,) + tuple(r[1:])).lastrowid
                            src_cols = [x[1] for x in source.conn.execute('PRAGMA table_info(observations)')]
                            if 'excluded' in src_cols:
                                obs = source.conn.execute('SELECT position,label,value,excluded,exclude_reason FROM observations WHERE revision_id=? ORDER BY position', (r[0],)).fetchall()
                                c.executemany('INSERT INTO observations(revision_id,position,label,value,excluded,exclude_reason) VALUES(?,?,?,?,?,?)', [(rid, p, l, v, ex, rs) for p, l, v, ex, rs in obs])
                            else:
                                c.executemany('INSERT INTO observations(revision_id,position,label,value,excluded,exclude_reason) VALUES(?,?,?,?,0,?)', [(rid, p, l, v, '') for p, l, v in source.conn.execute('SELECT position,label,value FROM observations WHERE revision_id=? ORDER BY position', (r[0],))])
                            c.execute('INSERT INTO revision_meta(revision_id,saved_by,reason,source,data_hash) VALUES(?,?,?,?,?)',
                                      (rid, 'import', IMPORT_REASON, '', revision_hash(c, rid, 'import', IMPORT_REASON, '')))
                            k += 1
                        c.execute('INSERT INTO imported VALUES(?,?)', (key, new_id))
                        audit(c, cli_actor(), '', 'import_db', f'dataset={new_id} name={name[:80]} revisions={k}')
                    added += 1; revs += k
        finally:
            source.close()
    return added, skipped, revs


def _integrity_ok(path):
    conn = sqlite3.connect(f'{Path(path).resolve().as_uri()}?mode=ro', uri=True)
    try:
        return conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    finally:
        conn.close()


def backup_db(data_dir, target):
    """Копия БД + контрольная сумма SHA-256 в файле <копия>.sha256 + проверка целостности копии."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open_store(data_dir) as s:
        s.backup(target)
    if not _integrity_ok(target):
        raise InputError('Копия создана, но проверка целостности SQLite не пройдена.')
    digest = sha256_hex(target.read_bytes())
    Path(str(target) + '.sha256').write_text(f'{digest}  {target.name}\n', encoding='utf-8')
    return digest


def verify_backup(path):
    path = Path(path)
    side = Path(str(path) + '.sha256')
    if not path.is_file() or not side.is_file():
        raise InputError('Нужны файл копии и файл .sha256 рядом с ним.')
    expected = side.read_text(encoding='utf-8').split()[0]
    return sha256_hex(path.read_bytes()) == expected and _integrity_ok(path)


def find_report_hash(data_dir, report_path):
    digest = sha256_hex(Path(report_path).read_bytes())
    with open_store(data_dir) as s:
        rows = s.conn.execute("SELECT id,ts_utc,username,detail FROM audit_log WHERE action='report' AND detail LIKE ?", (f'%sha256={digest}%',)).fetchall()
    return digest, rows

