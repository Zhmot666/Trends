import unittest, sqlite3
import oot_web, oot_db
from testutil import Base, H, PW


class Web2Tests(Base):
    def report(self, c, rid):
        return c.post('/api/report', json={'revision_id': rid}, headers=H)

    def test_report_content(self):
        c = self.client('ivanov')
        r = self.save(c, [1, 2, 3, 4, 5, 6, 7], lower='0', upper='6.5', title='Показатель', name='Мой набор')
        x = self.report(c, r['revision_id'])
        self.assertEqual(x.status_code, 200); self.assertIn('text/html', x.headers['content-type']); self.assertIn('attachment', x.headers['content-disposition'])
        t = x.text
        for s in ('<svg', 'Сформировал: ivanov', 'Иванов Иван Иванович', 'Мой набор', 'версия: 1', '6 возрастающих/убывающих: 1 (S0) — 7 (S6)',
                  'Вне допуска: 7 (S6)', 'За допуском: 1', 'Не оценивались из-за малого окна', 'НЕ СОГЛАСОВАНА', 'не подписано', 'SHA-256'):
            self.assertIn(s, t, s)
        self.assertEqual(t.count('6 возрастающих/убывающих:'), 1)
        self.assertNotIn('ПРОТОТИП', t)

    def test_report_escapes_html(self):
        c = self.client('ivanov'); xs = '<script>alert(1)</script>'
        r = self.save(c, range(6), title=xs, name=xs, unit=xs)
        t = self.report(c, r['revision_id']).text
        self.assertNotIn(xs, t); self.assertIn('&lt;script&gt;', t)
        r2 = c.post('/api/save', json=self.payload(range(6), name='N2') | {'rows': [[xs, i] for i in range(6)]}, headers=H).json()
        self.assertNotIn(xs, self.report(c, r2['revision_id']).text)

    def test_report_matches_analysis(self):
        c = self.client('ivanov'); v = [10, 11, 10.5, 10.2, 10.8, 10.4, 11.5, 10.1]
        a = c.post('/api/analyze', json=self.payload(v), headers=H).json(); r = self.save(c, v)
        t = self.report(c, r['revision_id']).text
        self.assertIn(f'среднее={a["mean"]:.12g}', t); self.assertIn(f'σ={a["sigma"]:.12g}', t)

    def test_report_requires_auth_csrf_valid(self):
        c = self.client(); self.assertEqual(c.post('/api/report', json={'revision_id': 1}, headers=H).status_code, 401)
        c = self.client('ivanov'); self.assertEqual(c.post('/api/report', json={'revision_id': 1}).status_code, 403)
        self.assertEqual(c.post('/api/report', json={'revision_id': 'x'}, headers=H).status_code, 400)
        self.assertEqual(self.report(c, 999).status_code, 400)

    def test_report_window(self):
        c = self.client('ivanov'); v = [100 + (i % 4) * 0.1 for i in range(40)]
        r = self.save(c, v, window_from='11', window_to='40')
        t = self.report(c, r['revision_id']).text
        self.assertIn('строки исходной таблицы 11–40 из 40', t); self.assertIn('n=30', t)

    def test_audit_login_save_report_logout(self):
        c = self.client()
        c.post('/api/login', json={'username': 'ivanov', 'password': 'bad'}, headers=H)
        c.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H)
        r = c.post('/api/save', json=self.payload(range(8)), headers=H).json(); self.report(c, r['revision_id']); c.post('/api/logout', headers=H)
        self.assertEqual(self.action_names()[-5:], ['login_fail', 'login_ok', 'save', 'report', 'logout'])
        det = {r[4]: r[5] for r in oot_db.audit_rows(self.dir, 100)}
        self.assertIn('dataset=1 seq=1', det['save']); self.assertIn('name=Набор rows=8', det['save']); self.assertIn('hash=', det['save'])
        self.assertEqual(det['login_fail'], 'user=ivanov'); self.assertIn('sha256=', det['report'])

    def test_password_never_logged(self):
        c = self.client(); c.post('/api/login', json={'username': 'ivanov', 'password': 'SecretPass999'}, headers=H)
        s = self.client('ivanov'); r = self.save(s); self.sign(s, r['revision_id'], 'performed', password='SecretPass999')
        self.assertNotIn('SecretPass999', str(oot_db.audit_rows(self.dir, 1000)))

    def test_chain_verifies_and_detects_tamper(self):
        c = self.client('ivanov'); self.save(c)
        ok, n, bad, last = oot_db.verify_audit(self.dir); self.assertTrue(ok); self.assertGreaterEqual(n, 3); self.assertEqual(len(last), 64)
        db = sqlite3.connect(oot_db.db_path(self.dir))
        with self.assertRaises(sqlite3.DatabaseError): db.execute("UPDATE audit_log SET username='x' WHERE id=1")
        with self.assertRaises(sqlite3.DatabaseError): db.execute('DELETE FROM audit_log WHERE id=1')
        db.rollback()
        db.execute('DROP TRIGGER audit_no_update'); db.execute("UPDATE audit_log SET detail='fake' WHERE id=2"); db.commit(); db.close()
        ok, n, bad, _ = oot_db.verify_audit(self.dir); self.assertEqual((ok, bad), (False, 2))

    def test_chain_detects_deleted_middle(self):
        c = self.client('ivanov'); self.save(c)
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute('DROP TRIGGER audit_no_delete'); db.execute('DELETE FROM audit_log WHERE id=2'); db.commit(); db.close()
        self.assertFalse(oot_db.verify_audit(self.dir)[0])

    def test_cli_actions_logged(self):
        oot_db.set_password(self.dir, 'ivanov', 'NewStr0ng!Pass1')
        self.assertTrue(any(a == 'password_set' and u.startswith('cli') for a, u in self.actions()))

    def test_init_is_idempotent_on_existing_db(self):
        oot_web.create_app(self.dir); oot_web.create_app(self.dir); self.assertTrue(oot_db.verify_audit(self.dir)[0])

    def test_proxy_ip(self):
        h = dict(H, **{'X-Forwarded-For': '10.1.2.3, 172.18.0.2'})
        a = oot_web.create_app(self.dir, trust_proxy=True); c = self.client(app=a)
        c.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=h)
        self.assertEqual([r[3] for r in oot_db.audit_rows(self.dir, 1)], ['10.1.2.3'])
        c2 = self.client(); c2.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=h)
        self.assertNotEqual(oot_db.audit_rows(self.dir, 1)[0][3], '10.1.2.3')

    def test_secure_cookie(self):
        a = oot_web.create_app(self.dir, cookie_secure=True); c = self.client(app=a)
        self.assertIn('Secure', c.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H).headers['set-cookie'])

    def test_throttle_logged_locked(self):
        c = self.client()
        for _ in range(6): c.post('/api/login', json={'username': 'ivanov', 'password': 'bad'}, headers=H)
        self.assertIn(('login_locked', '-'), self.actions())


if __name__ == '__main__':
    unittest.main()
