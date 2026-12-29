"""OOT Web 1.1 — HTTP-слой (WSGI). Требования: Docs/Validation/URS-OOT-001.docx."""
import os, sys, json, time, re, threading, traceback, mimetypes, secrets
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs
from oot_core import number, limits, parse_text, analyze, color, InputError, APP_VERSION
from oot_storage import Store
from oot_report import build_report
import oot_db
from oot_db import (init_db, open_store, db_path, audit, verify_audit, audit_rows, add_user, set_password, list_users,
                    import_db, check_password, DUMMY_HASH, now_utc, txn, sha256_hex, SIGN_ROLE, MEANING_RU)

SESSION_HOURS = 12
IDLE_MINUTES = int(os.environ.get('OOT_IDLE_MIN', '30'))
MAX_BODY = 5 * 1024 * 1024
MAX_ROWS = 10000
STATIC = Path(__file__).parent / 'static'
RESTRICTED_OK = {('GET', '/api/me'), ('POST', '/api/change_password')}


class HttpError(Exception):
    def __init__(self, status, message, **extra):
        self.status = status; self.message = message; self.extra = extra


class Raw:
    def __init__(self, data, ctype, headers=()):
        self.data = data; self.ctype = ctype; self.headers = list(headers)


def to_int(x):
    if x is None or (isinstance(x, str) and not x.strip()):
        return None
    if isinstance(x, bool):
        raise InputError('Границы окна расчёта должны быть целыми числами.')
    if isinstance(x, int):
        return x
    if isinstance(x, str) and re.fullmatch(r'\s*-?\d+\s*', x):
        return int(x)
    raise InputError('Границы окна расчёта должны быть целыми числами.')


def get_int(p, key):
    v = p.get(key)
    if isinstance(v, bool) or not isinstance(v, int):
        raise InputError(f'Неверное значение поля {key}.')
    return v


def _excluded_flag(x):
    if x in (False, 0, '0', '', None):
        return 0
    if x in (True, 1, '1'):
        return 1
    raise InputError('Признак исключения точки должен быть логическим.')


def clean_rows(raw):
    if not isinstance(raw, list):
        raise InputError('Данные должны быть списком строк.')
    if len(raw) > MAX_ROWS:
        raise InputError(f'Слишком много строк (максимум {MAX_ROWS}).')
    out = []
    for r in raw:
        if not isinstance(r, (list, tuple)) or len(r) not in (2, 3, 4) or isinstance(r[1], bool):
            raise InputError('Неверная строка данных.')
        label = str(r[0]).strip()
        if not label:
            raise InputError('Пустая метка.')
        excluded = _excluded_flag(r[2]) if len(r) >= 3 else 0
        reason = str(r[3]).strip()[:500] if len(r) == 4 else ''
        if excluded and len(reason) < 3:
            raise InputError('Для исключённой из расчёта точки укажите обоснование (не менее 3 символов).')
        if not excluded:
            reason = ''
        out.append((label, number(r[1]), excluded, reason))
    return out


def skipped_note(n):
    s = []
    if n < 14: s.append('14 чередующихся (нужно не менее 14 точек)')
    if n < 15: s.append('15 внутри ±1σ (нужно не менее 15 точек)')
    return ' Не оценивались из-за малого окна: ' + '; '.join(s) + '.' if s else ''


def run_analysis(p):
    rows = clean_rows(p.get('rows'))
    a, b = to_int(p.get('window_from')), to_int(p.get('window_to'))
    n = len(rows)
    if n == 0:
        raise InputError('Нет данных.')
    end = b if b is not None else n
    start = a if a is not None else max(1, end - 29)
    if not 1 <= start <= end <= n:
        raise InputError(f'Окно расчёта должно находиться в диапазоне строк 1–{n}.')
    if end - start + 1 > 30:
        raise InputError('В расчётное окно можно включить не более 30 строк. Остальные данные в таблице и БД сохраняются.')
    win = rows[start - 1:end]
    included = [(l, v) for l, v, ex, _ in win if not ex]
    excluded = [{'pos': start + i, 'label': l, 'value': v, 'reason': rs} for i, (l, v, ex, rs) in enumerate(win) if ex]
    if len(included) < 6 or len(included) > 30:
        raise InputError(f'После исключения точек в расчёте должно остаться 6–30 значений (сейчас {len(included)}).')
    r = analyze(included, p.get('method', 'mr'), p.get('lower'), p.get('upper'))
    m, s = r['mean'], r['sigma']
    hits = [{'rule': rule, 'a': x, 'b': y, 'label_a': included[x][0], 'label_b': included[y][0]} for rule, x, y in r['hits']]
    note = (' σ=0: критерий 15 не оценивается.' if s == 0 else '') + skipped_note(len(included))
    if excluded:
        note += ' Исключено из расчёта: ' + str(len(excluded)) + '.'
    return {'window': {'start': start, 'end': end, 'n': n}, 'rows': [[l, v] for l, v in included],
            'table': [[l, v, ex, rs] for l, v, ex, rs in win], 'excluded': excluded,
            'mean': m, 'sigma': s, 'lcl': m - 3 * s, 'ucl': m + 3 * s, 'lower': r['lower'], 'upper': r['upper'],
            'hits': hits, 'bad': r['bad'], 'colors': [color(i, r['hits']) for i in range(len(included))],
            'note': note}


def client_ip(environ, trust_proxy):
    if trust_proxy:
        x = environ.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
        if x:
            return x[:45]
    return environ.get('REMOTE_ADDR', '')


def create_app(data_dir, cookie_secure=False, trust_proxy=False):
    data_dir = Path(data_dir)
    init_db(data_dir)
    fails = {}; lock = threading.Lock()

    def log(username, ip, action, detail=''):
        with open_store(data_dir) as s:
            audit(s.conn, username, ip, action, detail)

    def thash(token):
        return sha256_hex(token.encode('utf-8'))

    def current_user(environ, ip=''):
        c = SimpleCookie(environ.get('HTTP_COOKIE', ''))
        if 'oot_session' not in c:
            return None
        th = thash(c['oot_session'].value); now = time.time()
        with open_store(data_dir) as s:
            row = s.conn.execute('SELECT username,created_ts,last_ts FROM sessions WHERE token_hash=?', (th,)).fetchone()
            if not row:
                return None
            if now - row[1] > SESSION_HOURS * 3600 or now - row[2] > IDLE_MINUTES * 60:
                with txn(s.conn):
                    s.conn.execute('DELETE FROM sessions WHERE token_hash=?', (th,))
                    audit(s.conn, row[0], ip, 'session_timeout', 'бездействие' if now - row[2] > IDLE_MINUTES * 60 else 'максимальная длительность')
                return None
            u = s.conn.execute('SELECT username,role,full_name,must_change,pwd_changed_utc FROM users WHERE username=? AND active=1', (row[0],)).fetchone()
            if not u:
                return None
            if now - row[2] > 10:
                s.conn.execute('UPDATE sessions SET last_ts=? WHERE token_hash=?', (now, th)); s.conn.commit()
        return {'username': u[0], 'role': u[1], 'full_name': u[2], 'must_change': bool(u[3]) or oot_db.password_expired(u[4]), 'token_hash': th}

    def public(user):
        return {k: user[k] for k in ('username', 'role', 'full_name', 'must_change')} | {'app_version': APP_VERSION, 'idle_minutes': IDLE_MINUTES}

    def body_json(environ):
        try: n = int(environ.get('CONTENT_LENGTH') or 0)
        except ValueError: n = 0
        if n > MAX_BODY: raise HttpError(413, 'Слишком большой запрос.')
        try:
            d = json.loads(environ['wsgi.input'].read(n) or b'{}')
        except ValueError:
            raise HttpError(400, 'Неверный JSON.')
        if not isinstance(d, dict): raise HttpError(400, 'Ожидается объект JSON.')
        return d

    def require(user, roles, ip, what):
        if user['role'] not in roles:
            log(user['username'], ip, 'access_denied', f'{what} role={user["role"]}')
            raise HttpError(403, 'Недостаточно прав для этого действия (роль ' + user['role'] + ').')


    def login(environ, ip):
        d = body_json(environ)
        username = str(d.get('username', '')).strip(); password = str(d.get('password', ''))
        k = (ip, username.lower())
        with lock:
            cnt, until = fails.get(k, (0, 0))
            locked = cnt >= 5 and until > time.time()
        if locked:
            log('-', ip, 'login_locked', 'user=' + username[:64])
            raise HttpError(429, 'Слишком много попыток. Подождите 5 минут.')
        with open_store(data_dir) as s:
            row = s.conn.execute('SELECT username,pass_hash,role,full_name,must_change,pwd_changed_utc,locked_until FROM users WHERE username=? AND active=1', (username,)).fetchone()
            if row and oot_db.is_locked(row[6]):
                audit(s.conn, '-', ip, 'login_locked', f'user={username[:64]} (учётная запись заблокирована до {row[6]})'); s.conn.commit()
                raise HttpError(429, 'Учётная запись временно заблокирована после неудачных попыток входа. Обратитесь к администратору или подождите.')
            ok = check_password(password, row[1] if row else DUMMY_HASH) and row is not None
            if not ok:
                with lock:
                    cnt, until = fails.get(k, (0, 0)); fails[k] = (cnt + 1, time.time() + 300)
                audit(s.conn, '-', ip, 'login_fail', 'user=' + username[:64]); s.conn.commit()
                if row: oot_db.register_failure(s.conn, row[0], ip)
                raise HttpError(401, 'Неверный логин или пароль.')
            with lock: fails.pop(k, None)
            token = secrets.token_urlsafe(32); now = time.time()
            with txn(s.conn):
                s.conn.execute('DELETE FROM sessions WHERE created_ts<? OR last_ts<?', (now - SESSION_HOURS * 3600, now - IDLE_MINUTES * 60))
                s.conn.execute("UPDATE users SET failed_count=0,locked_until='' WHERE username=?", (row[0],))
                s.conn.execute('INSERT INTO sessions VALUES(?,?,?,?,?)', (thash(token), row[0], now, now, ip))
                audit(s.conn, row[0], ip, 'login_ok')
        cookie = f'oot_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS*3600}' + ('; Secure' if cookie_secure else '')
        must = bool(row[4]) or oot_db.password_expired(row[5])
        return 200, {'username': row[0], 'role': row[2], 'full_name': row[3], 'must_change': must, 'app_version': APP_VERSION, 'idle_minutes': IDLE_MINUTES}, [('Set-Cookie', cookie)]

    def change_password(user, environ, ip):
        p = body_json(environ)
        oot_db.change_own_password(data_dir, user['username'], str(p.get('old', '')), str(p.get('new', '')), ip, user['token_hash'])
        return 200, {'ok': True}

    def datasets(user, environ):
        q = parse_qs(environ.get('QUERY_STRING', '')).get('q', [''])[0].strip().casefold()
        with open_store(data_dir) as s:
            rows = s.conn.execute('SELECT d.id,d.name,COUNT(r.id),MAX(r.saved_utc) FROM datasets d LEFT JOIN revisions r ON r.dataset_id=d.id GROUP BY d.id ORDER BY d.id DESC').fetchall()
        return 200, [{'id': i, 'name': n, 'count': c, 'last_utc': t} for i, n, c, t in rows if q in n.casefold()]

    def revisions(user, did):
        with open_store(data_dir) as s:
            rows = s.conn.execute('SELECT r.id,r.seq,r.saved_utc,r.title,(SELECT COUNT(*) FROM observations o WHERE o.revision_id=r.id),COALESCE(m.saved_by,""),COALESCE(m.reason,""),'
                                  '(SELECT GROUP_CONCAT(meaning) FROM signatures g WHERE g.revision_id=r.id) FROM revisions r LEFT JOIN revision_meta m ON m.revision_id=r.id WHERE r.dataset_id=? ORDER BY r.seq DESC', (did,)).fetchall()
        return 200, [{'id': a, 'seq': b, 'saved_utc': c, 'title': d, 'n': e, 'saved_by': f, 'reason': g, 'signed': sorted(h.split(',')) if h else []} for a, b, c, d, e, f, g, h in rows]

    def revision(user, rid):
        with open_store(data_dir) as s:
            d = oot_db.load_revision_full(s, rid)
        d['rows'] = [[l, v, int(ex), rs] for l, v, ex, rs in d['rows']]
        return 200, d
    def save(user, environ, ip):
        require(user, ('editor',), ip, 'save')
        p = body_json(environ)
        did = p.get('dataset_id')
        if did is not None and (isinstance(did, bool) or not isinstance(did, int)):
            raise InputError('Неверный ID набора.')
        name = str(p.get('name', '')).strip()
        lo, hi = limits(p.get('lower'), p.get('upper'))
        rows = clean_rows(p.get('rows'))
        wf, wt = to_int(p.get('window_from')), to_int(p.get('window_to'))
        reason = str(p.get('reason', '')).strip()[:500]
        if did is None:
            reason = reason or 'Создание набора'
        elif len(reason) < 3:
            raise InputError('Укажите причину изменения (не менее 3 символов): она фиксируется в журнале.')
        base, force = p.get('base_seq'), bool(p.get('force'))
        if did is not None and (isinstance(base, bool) or not isinstance(base, int)):
            raise InputError('Не указана версия, на основе которой вносятся изменения (base_seq).')

        def extra(conn, d2, rid, seq):
            if did is not None:
                old = conn.execute('SELECT name FROM datasets WHERE id=?', (did,)).fetchone()
                if name != old[0]:
                    raise HttpError(409, 'Название изменено.', code='name_changed')
                if base != seq - 1 and not force:
                    raise HttpError(409, 'Набор изменён другим пользователем.', code='conflict', latest_seq=seq - 1)
            h = oot_db.revision_hash(conn, rid, user['username'], reason, '')
            conn.execute('INSERT INTO revision_meta(revision_id,saved_by,reason,source,data_hash) VALUES(?,?,?,?,?)', (rid, user['username'], reason, '', h))
            forced = ' FORCE' if (force and did is not None and base != seq - 1) else ''
            n_ex = sum(1 for row in rows if row[2])
            audit(conn, user['username'], ip, 'save', f'dataset={d2} seq={seq} rev={rid} name={name[:80]} rows={len(rows)} excluded={n_ex} reason={reason[:200]} hash={h}' + forced)

        with open_store(data_dir) as s:
            did, rid, seq = s.save(did, name, str(p.get('title', '')), str(p.get('unit', '')), p.get('method', 'mr'), lo, hi, rows, wf, wt, extra)
        return 200, {'dataset_id': did, 'revision_id': rid, 'seq': seq}


    def sign(user, environ, ip):
        p = body_json(environ)
        rid, meaning = get_int(p, 'revision_id'), str(p.get('meaning', ''))
        if meaning not in SIGN_ROLE:
            raise InputError('Неизвестный смысл подписи.')
        require(user, (SIGN_ROLE[meaning],), ip, 'sign:' + meaning)
        with open_store(data_dir) as s:
            c = s.conn
            row = c.execute('SELECT pass_hash,full_name FROM users WHERE username=? AND active=1', (user['username'],)).fetchone()
            if not check_password(str(p.get('password', '')), row[0]):
                audit(c, user['username'], ip, 'sign_fail', f'rev={rid} meaning={meaning}: неверный пароль'); c.commit()
                oot_db.register_failure(c, user['username'], ip)
                raise HttpError(403, 'Пароль неверен. Подпись не поставлена.')
            if not row[1]:
                raise InputError('В учётной записи не указано ФИО — подпись невозможна. Обратитесь к администратору.')
            comment = str(p.get('comment', '')).strip()[:500]
            with txn(c):
                d = oot_db.load_revision_full(s, rid)
                if not d['integrity_ok']:
                    raise HttpError(409, 'Контрольная сумма версии не совпадает: данные изменены вне приложения. Подпись невозможна.')
                if d['seq'] != d['latest_seq']:
                    raise HttpError(409, 'Подписывать можно только последнюю версию набора.')
                have = {x['meaning']: x for x in d['signatures']}
                if meaning in have:
                    raise HttpError(409, 'Эта версия уже подписана с таким смыслом.')
                if meaning == 'performed' and d['saved_by'] != user['username'] and d['saved_by'] not in ('import', 'unknown (legacy)'):
                    raise HttpError(403, 'Подпись «Выполнил» ставит автор версии.')
                if meaning == 'approved':
                    if 'performed' not in have:
                        raise HttpError(409, 'Сначала версия должна быть подписана исполнителем («Выполнил»).')
                    if user['username'] in (d['saved_by'], have['performed']['username']):
                        raise HttpError(403, 'Разделение обязанностей: согласующий не может быть автором версии или исполнителем.')
                now = now_utc()
                sh = oot_db.sig_hash(rid, meaning, user['username'], row[1], now, d['data_hash'], comment)
                c.execute('INSERT INTO signatures(revision_id,meaning,username,full_name,signed_utc,data_hash,comment,sig_hash) VALUES(?,?,?,?,?,?,?,?)',
                          (rid, meaning, user['username'], row[1], now, d['data_hash'], comment, sh))
                audit(c, user['username'], ip, 'sign', f'dataset={d["dataset_id"]} seq={d["seq"]} rev={rid} meaning={meaning} hash={d["data_hash"]}')
        return 200, {'ok': True, 'signed_utc': now, 'meaning': meaning}

    def report(user, environ, ip):
        p = body_json(environ)
        rid = get_int(p, 'revision_id')
        with open_store(data_dir) as s:
            d = oot_db.load_revision_full(s, rid)
        if not d['integrity_ok']:
            log(user['username'], ip, 'report_blocked', f'rev={rid}: контрольная сумма версии не совпадает')
            raise HttpError(409, 'Контрольная сумма версии не совпадает: отчёт не формируется.')
        res = run_analysis({'rows': d['rows'], 'method': d['method'], 'lower': d['lower'], 'upper': d['upper'], 'window_from': d['window_from'], 'window_to': d['window_to']})
        data = build_report(user, d, res, now_utc()).encode('utf-8'); digest = sha256_hex(data)
        log(user['username'], ip, 'report', f'dataset={d["dataset_id"]} seq={d["seq"]} rev={rid} name={d["name"][:80]} sha256={digest}')
        return 200, Raw(data, 'text/html; charset=utf-8', [('Content-Disposition', f'attachment; filename="oot_report_{d["dataset_id"]}_v{d["seq"]}.html"'), ('X-Report-SHA256', digest)])

    def parse(user, environ):
        p = body_json(environ)
        rows = parse_text(str(p.get('text', '')), bool(p.get('header')))
        return 200, {'rows': [[l, v] for l, v in rows]}


    def audit_view(user, environ, ip):
        require(user, ('admin', 'approver'), ip, 'audit_view')
        q = parse_qs(environ.get('QUERY_STRING', ''))
        try: limit = max(1, min(1000, int(q.get('limit', ['200'])[0])))
        except ValueError: limit = 200
        ok, n, bad, last = verify_audit(data_dir)
        return 200, {'chain_ok': ok, 'entries': n, 'bad_id': bad, 'last_hash': last,
                     'rows': [{'id': a, 'ts_utc': b, 'username': c, 'ip': d, 'action': e, 'detail': f} for a, b, c, d, e, f in audit_rows(data_dir, limit)]}

    def verify_view(user, ip):
        require(user, ('admin', 'approver'), ip, 'verify')
        problems, stat = oot_db.verify_data(data_dir)
        log(user['username'], ip, 'verify_data', f'problems={len(problems)}')
        return 200, {'ok': not problems, 'problems': problems, 'stat': stat}

    def users_api(user, method, path, environ, ip):
        require(user, ('admin',), ip, 'users')
        if method == 'GET':
            keys = ('username', 'role', 'active', 'created_utc', 'full_name', 'must_change', 'locked_until', 'pwd_changed_utc')
            return 200, [dict(zip(keys, r)) for r in list_users(data_dir)]
        p = body_json(environ); u = str(p.get('username', '')).strip()
        if path == '/api/users/add':
            add_user(data_dir, u, str(p.get('password', '')), str(p.get('role', '')), str(p.get('full_name', '')), True, user['username'])
        elif path == '/api/users/update':
            oot_db.update_user(data_dir, u, p.get('role'), p.get('full_name'), p.get('active'), user['username'], ip)
        elif path == '/api/users/reset_password':
            set_password(data_dir, u, str(p.get('password', '')), True, user['username'], ip)
        elif path == '/api/users/unlock':
            oot_db.unlock_user(data_dir, u, user['username'], ip)
        else:
            raise HttpError(404, 'Не найдено.')
        return 200, {'ok': True}

    def static_file(path):
        name = 'index.html' if path in ('/', '/index.html') else path[len('/static/'):] if path.startswith('/static/') else None
        if not name or not re.fullmatch(r'[A-Za-z0-9_.\-]+', name) or name.startswith('.'):
            raise HttpError(404, 'Не найдено.')
        f = STATIC / name
        if not f.is_file(): raise HttpError(404, 'Не найдено.')
        ctype = (mimetypes.guess_type(name)[0] or 'application/octet-stream')
        if ctype.startswith('text/') or ctype in ('application/javascript', 'text/javascript'): ctype += '; charset=utf-8'
        return f.read_bytes(), ctype

    SEC = [('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'),
           ('Content-Security-Policy', "default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'"),
           ('Cache-Control', 'no-store')]
    REASONS = {200: 'OK', 400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed',
               409: 'Conflict', 413: 'Payload Too Large', 429: 'Too Many Requests', 500: 'Internal Server Error'}

    def app(environ, start_response):
        extra = []; ip = client_ip(environ, trust_proxy)
        try:
            method, path = environ['REQUEST_METHOD'], environ.get('PATH_INFO', '/')
            if not path.startswith('/api/'):
                if method != 'GET': raise HttpError(405, 'Метод не поддерживается.')
                data, ctype = static_file(path)
                start_response('200 OK', [('Content-Type', ctype), ('Content-Length', str(len(data)))] + SEC)
                return [data]
            if method == 'POST' and environ.get('HTTP_X_REQUESTED_WITH') != 'oot':
                raise HttpError(403, 'Запрос отклонён.')
            if method == 'POST' and path == '/api/login':
                status, obj, extra = login(environ, ip)
            elif method == 'POST' and path == '/api/logout':
                u = current_user(environ, ip)
                if u:
                    with open_store(data_dir) as s:
                        with txn(s.conn):
                            s.conn.execute('DELETE FROM sessions WHERE token_hash=?', (u['token_hash'],))
                            audit(s.conn, u['username'], ip, 'logout')
                status, obj, extra = 200, {'ok': True}, [('Set-Cookie', 'oot_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')]
            else:
                user = current_user(environ, ip)
                if not user: raise HttpError(401, 'Требуется вход.')
                if user['must_change'] and (method, path) not in RESTRICTED_OK:
                    raise HttpError(403, 'Необходимо сменить пароль.', code='password_change_required')
                m = None
                if method == 'GET' and path == '/api/me': status, obj = 200, public(user)
                elif method == 'POST' and path == '/api/change_password': status, obj = change_password(user, environ, ip)
                elif method == 'GET' and path == '/api/datasets': status, obj = datasets(user, environ)
                elif method == 'GET' and (m := re.fullmatch(r'/api/datasets/(\d+)/revisions', path)): status, obj = revisions(user, int(m.group(1)))
                elif method == 'GET' and (m := re.fullmatch(r'/api/revisions/(\d+)', path)): status, obj = revision(user, int(m.group(1)))
                elif method == 'POST' and path == '/api/parse': status, obj = parse(user, environ)
                elif method == 'POST' and path == '/api/analyze': status, obj = 200, run_analysis(body_json(environ))
                elif method == 'POST' and path == '/api/save': status, obj = save(user, environ, ip)
                elif method == 'POST' and path == '/api/sign': status, obj = sign(user, environ, ip)
                elif method == 'POST' and path == '/api/report': status, obj = report(user, environ, ip)
                elif method == 'GET' and path == '/api/audit': status, obj = audit_view(user, environ, ip)
                elif method == 'GET' and path == '/api/verify': status, obj = verify_view(user, ip)
                elif (path == '/api/users' and method == 'GET') or (method == 'POST' and path.startswith('/api/users/')): status, obj = users_api(user, method, path, environ, ip)
                else: raise HttpError(404, 'Не найдено.')
        except HttpError as e:
            status, obj = e.status, dict(e.extra, error=e.message)
        except InputError as e:
            status, obj = 400, {'error': str(e)}
        except Exception:
            traceback.print_exc(file=sys.stderr)
            status, obj = 500, {'error': 'Внутренняя ошибка сервера.'}
        if isinstance(obj, Raw):
            data = obj.data; hdrs = [('Content-Type', obj.ctype), ('Content-Length', str(len(data)))] + obj.headers
        else:
            data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            hdrs = [('Content-Type', 'application/json; charset=utf-8'), ('Content-Length', str(len(data)))]
        start_response(f'{status} {REASONS.get(status, "Error")}', hdrs + SEC + extra)
        return [data]
    return app


def create_default_app():
    return create_app(os.environ.get('OOT_DATA', 'data'), os.environ.get('OOT_COOKIE_SECURE') == '1', os.environ.get('OOT_TRUST_PROXY') == '1')



