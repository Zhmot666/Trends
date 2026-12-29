import unittest, sqlite3, httpx
from contextlib import closing
import oot_web, oot_db
from oot_storage import Store
from testutil import Base, H, PW


class WebTests(Base):
    def test_auth_required(self):
        c = self.client()
        self.assertEqual(c.get('/api/datasets').status_code, 401)
        self.assertEqual(c.get('/api/me').status_code, 401)

    def test_login_wrong_and_ok(self):
        c = self.client()
        self.assertEqual(c.post('/api/login', json={'username': 'ivanov', 'password': 'bad'}, headers=H).status_code, 401)
        self.assertEqual(c.post('/api/login', json={'username': 'nobody', 'password': 'x'}, headers=H).status_code, 401)
        c = self.client('ivanov'); d = c.get('/api/me').json()
        self.assertEqual((d['username'], d['role'], d['full_name'], d['must_change']), ('ivanov', 'editor', 'Иванов Иван Иванович', False))

    def test_cookie_flags(self):
        c = httpx.Client(transport=httpx.WSGITransport(app=self.app), base_url='http://t')
        sc = c.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H).headers['set-cookie']
        self.assertIn('HttpOnly', sc); self.assertIn('SameSite=Strict', sc)

    def test_csrf_header_required(self):
        c = self.client('ivanov')
        self.assertEqual(c.post('/api/parse', json={'text': '1'}).status_code, 403)

    def test_logout_invalidates_session_on_server(self):
        c = self.client('ivanov'); tok = c.cookies['oot_session']
        c.post('/api/logout', headers=H)
        c2 = httpx.Client(transport=httpx.WSGITransport(app=self.app), base_url='http://t'); c2.cookies.set('oot_session', tok)
        self.assertEqual(c2.get('/api/me').status_code, 401)

    def test_tampered_token(self):
        c = self.client('ivanov'); tok = c.cookies['oot_session']
        c.cookies.clear(); c.cookies.set('oot_session', tok[:-3] + 'abc')
        self.assertEqual(c.get('/api/me').status_code, 401)

    def test_throttle(self):
        c = self.client()
        for _ in range(5): c.post('/api/login', json={'username': 'ivanov', 'password': 'bad'}, headers=H)
        self.assertEqual(c.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H).status_code, 429)

    def test_analyze_merge(self):
        c = self.client('ivanov'); r = c.post('/api/analyze', json=self.payload([1, 2, 3, 4, 5, 6, 7]), headers=H); d = r.json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(h['rule'], h['a'], h['b']) for h in d['hits']], [('6 возрастающих/убывающих', 0, 6)])
        self.assertEqual(d['colors'][3], '#db7300')

    def test_analyze_window_and_limits(self):
        c = self.client('ivanov'); vals = [100 + (i % 3) * 0.1 for i in range(40)]
        d = c.post('/api/analyze', json=self.payload(vals, window_from='11', window_to='40', lower='99', upper='100.15'), headers=H).json()
        self.assertEqual(d['window'], {'start': 11, 'end': 40, 'n': 40}); self.assertEqual(len(d['rows']), 30); self.assertTrue(d['bad'])
        r = c.post('/api/analyze', json=self.payload(vals, window_from='1', window_to='40'), headers=H); self.assertEqual(r.status_code, 400)

    def test_analyze_exclude_requires_reason(self):
        c = self.client('ivanov')
        rows = self.rows(range(8)); rows[2] = ['S2', 2, 1, '']
        self.assertEqual(c.post('/api/analyze', json=self.payload([]) | {'rows': rows}, headers=H).status_code, 400)
        rows[2] = ['S2', 2, 1, 'повторный анализ']
        d = c.post('/api/analyze', json=self.payload([]) | {'rows': rows}, headers=H).json()
        self.assertEqual(len(d['rows']), 7); self.assertEqual(d['excluded'][0]['reason'], 'повторный анализ')
        self.assertEqual([x[0] for x in d['rows']], ['S0', 'S1', 'S3', 'S4', 'S5', 'S6', 'S7'])

    def test_save_load_excluded_point(self):
        c = self.client('ivanov')
        rows = self.rows(range(8)); rows[1] = ['S1', 1, True, 'ошибка ввода']
        r = c.post('/api/save', json=self.payload(range(8)) | {'rows': rows}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        d = c.get(f"/api/revisions/{r.json()['revision_id']}").json()
        self.assertEqual(d['rows'][1], ['S1', 1.0, 1, 'ошибка ввода']); self.assertTrue(d['integrity_ok'])
        t = c.post('/api/report', json={'revision_id': r.json()['revision_id']}, headers=H).text
        self.assertIn('ошибка ввода', t); self.assertIn('исключена', t)

    def test_analyze_bad_input(self):
        c = self.client('ivanov')
        for bad in ([['a', 'xx']] * 6, [['', 1]] * 6, 'abc', [['a', True]] * 6):
            self.assertEqual(c.post('/api/analyze', json=self.payload([]) | {'rows': bad}, headers=H).status_code, 400)
        self.assertEqual(c.post('/api/analyze', json=self.payload(range(6), window_from=1.5), headers=H).status_code, 400)

    def test_parse(self):
        c = self.client('ivanov'); r = c.post('/api/parse', json={'text': 'A;1,5\nB;2'}, headers=H)
        self.assertEqual(r.json()['rows'], [['A', 1.5], ['B', 2.0]])
        self.assertEqual(c.post('/api/parse', json={'text': 'A;x'}, headers=H).status_code, 400)

    def test_save_load_list(self):
        c = self.client('ivanov'); r = self.save(c, range(8), lower='0', upper='10', window_from='2', window_to='8')
        self.assertEqual(r['seq'], 1)
        ds = c.get('/api/datasets').json(); self.assertEqual((ds[0]['name'], ds[0]['count']), ('Набор', 1))
        rv = c.get(f"/api/datasets/{r['dataset_id']}/revisions").json(); self.assertEqual(rv[0]['saved_by'], 'ivanov')
        d = c.get(f"/api/revisions/{rv[0]['id']}").json()
        self.assertEqual((d['lower'], d['upper'], d['window_from'], d['window_to'], len(d['rows'])), (0, 10, 2, 8, 8))
        self.assertTrue(d['integrity_ok']); self.assertEqual(len(d['data_hash']), 64); self.assertEqual(d['signatures'], [])
        self.assertEqual(c.get('/api/datasets?q=набор').json()[0]['id'], r['dataset_id']); self.assertEqual(c.get('/api/datasets?q=zzz').json(), [])

    def test_roles_cannot_save(self):
        for u in ('viewer1', 'petrov', 'admin1'):
            c = self.client(u); self.assertEqual(c.post('/api/save', json=self.payload(range(8)), headers=H).status_code, 403, u)
            self.assertEqual(c.get('/api/datasets').status_code, 200)
        self.assertIn('access_denied', self.action_names())

    def test_invalid_save_not_stored(self):
        c = self.client('ivanov')
        self.assertEqual(c.post('/api/save', json=self.payload(range(8), lower='5', upper='1'), headers=H).status_code, 400)
        self.assertEqual(c.post('/api/save', json=self.payload(range(8), name='  '), headers=H).status_code, 400)
        self.assertEqual(c.get('/api/datasets').json(), [])

    def test_name_changed(self):
        c = self.client('ivanov'); r = self.save(c)
        x = c.post('/api/save', json=self.payload(range(8), dataset_id=r['dataset_id'], name='Другое', base_seq=1, reason='тест'), headers=H)
        self.assertEqual((x.status_code, x.json()['code']), (409, 'name_changed'))
        self.assertEqual(len(c.get(f"/api/datasets/{r['dataset_id']}/revisions").json()), 1)

    def test_conflict_and_force(self):
        a = self.client('ivanov'); b = self.client('editor2'); did = self.save(a)['dataset_id']
        k = dict(dataset_id=did, base_seq=1, reason='правка')
        self.assertEqual(b.post('/api/save', json=self.payload(range(8), **k), headers=H).json()['seq'], 2)
        x = a.post('/api/save', json=self.payload(range(8), **k), headers=H)
        self.assertEqual((x.status_code, x.json()['code'], x.json()['latest_seq']), (409, 'conflict', 2))
        self.assertEqual(len(a.get(f'/api/datasets/{did}/revisions').json()), 2)
        self.assertEqual(a.post('/api/save', json=self.payload(range(8), force=True, **k), headers=H).json()['seq'], 3)
        self.assertTrue(any('FORCE' in r[5] for r in oot_db.audit_rows(self.dir, 100) if r[4] == 'save'))

    def test_static_and_traversal(self):
        c = self.client(); self.assertEqual(c.get('/').status_code, 200)
        self.assertIn('Content-Security-Policy', c.get('/').headers)
        for p in ('/static/../oot_web.py', '/static/..%2Foot_web.py', '/static/.secret', '/oot_web.py', '/static/nonexistent.js'):
            self.assertEqual(c.get(p).status_code, 404, p)
        self.assertEqual(c.post('/').status_code, 405)

    def test_import_db_idempotent(self):
        src = self.dir / 'old.sqlite3'; s = Store(src)
        did, _, _ = s.save(None, 'Старый', 'P', 'u', 's', 1, 5, [(f'a{i}', float(i)) for i in range(6)], None, None)
        s.save(did, 'Старый', 'P', 'u', 'mr', None, None, [(f'a{i}', float(i)) for i in range(7)], 1, 7); s.close()
        self.assertEqual(oot_db.import_db(self.dir, src), (1, 0, 2)); self.assertEqual(oot_db.import_db(self.dir, src), (0, 1, 0))
        c = self.client('ivanov'); ds = c.get('/api/datasets').json(); self.assertEqual((ds[0]['name'], ds[0]['count']), ('Старый', 2))
        rv = c.get(f"/api/datasets/{ds[0]['id']}/revisions").json(); self.assertEqual([r['saved_by'] for r in rv], ['import', 'import'])
        d = c.get(f"/api/revisions/{rv[0]['id']}").json(); self.assertEqual(d['method'], 'mr'); self.assertTrue(d['integrity_ok'])
        self.assertEqual(oot_db.verify_data(self.dir)[0], [])

    def test_import_old_v1_db(self):
        src = self.dir / 'v1.db'; c0 = sqlite3.connect(src)
        c0.executescript("""CREATE TABLE datasets(id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_utc TEXT NOT NULL);
        CREATE TABLE revisions(id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES datasets(id), seq INTEGER NOT NULL, saved_utc TEXT NOT NULL, title TEXT NOT NULL, unit TEXT NOT NULL, method TEXT NOT NULL CHECK(method IN ('s','mr')), lower_limit REAL, upper_limit REAL, app_version TEXT NOT NULL, UNIQUE(dataset_id,seq));
        CREATE TABLE observations(revision_id INTEGER NOT NULL REFERENCES revisions(id), position INTEGER NOT NULL, label TEXT NOT NULL, value REAL NOT NULL, PRIMARY KEY(revision_id,position));
        INSERT INTO datasets VALUES(1,'old','2024-01-01'); INSERT INTO revisions VALUES(1,1,1,'2024-01-01','P','u','s',NULL,NULL,'0.4');
        INSERT INTO observations VALUES(1,0,'a',1.0); PRAGMA user_version=1;"""); c0.commit(); c0.close()
        self.assertEqual(oot_db.import_db(self.dir, src), (1, 0, 1))
        with closing(sqlite3.connect(src)) as c1: self.assertEqual(c1.execute('PRAGMA user_version').fetchone()[0], 1)

    def test_user_rules(self):
        bad = (('a', PW), ('ok_user', 'short'), ('bad name!', PW), ('ok_user', 'alllowercase1'), ('ok_user', 'Ok_user12345X'))
        for u, p in bad:
            with self.assertRaises(Exception, msg=u + p): oot_db.add_user(self.dir, u, p, 'viewer')
        with self.assertRaises(Exception): oot_db.add_user(self.dir, 'IVANOV', PW, 'viewer')
        with self.assertRaises(Exception): oot_db.add_user(self.dir, 'noname', PW, 'editor')

    def test_desktop_compat(self):
        c = self.client('ivanov'); self.save(c)
        s = Store(oot_db.db_path(self.dir)); self.assertEqual(len(s.list_revisions()), 1); s.close()


if __name__ == '__main__':
    unittest.main()
