"""GMP-тесты OOT Web 1.0, часть 2: роли, пароли, сессии, миграция, резервные копии. ID теста = ID в протоколе OQ."""
import unittest, sqlite3, time, tempfile
from pathlib import Path
import oot_web, oot_db
from oot_storage import Store
from testutil import Base, H, PW, USERS


class AccessTests(Base):
    def test_oq_acc_01_role_matrix(self):
        calls = {'audit': '/api/audit', 'verify': '/api/verify', 'users': '/api/users'}
        allowed = {'audit': ('admin1', 'petrov'), 'verify': ('admin1', 'petrov'), 'users': ('admin1',)}
        for u, _, _ in USERS:
            c = self.client(u)
            for k, path in calls.items():
                self.assertEqual(c.get(path, headers=H).status_code, 200 if u in allowed[k] else 403, (u, k))

    def test_oq_acc_02_admin_manages_users(self):
        a = self.client('admin1')
        new = {'username': 'newuser', 'full_name': 'Новый Н.Н.', 'role': 'viewer', 'password': 'Tmp#Passw0rd1'}
        self.assertEqual(a.post('/api/users/add', json=new, headers=H).status_code, 200)
        c = self.client(); r = c.post('/api/login', json={'username': 'newuser', 'password': 'Tmp#Passw0rd1'}, headers=H)
        self.assertTrue(r.json()['must_change'])
        x = c.get('/api/datasets'); self.assertEqual((x.status_code, x.json()['code']), (403, 'password_change_required'))
        self.assertEqual(c.get('/api/me').status_code, 200)
        r = c.post('/api/change_password', json={'old': 'Tmp#Passw0rd1', 'new': 'Mine#Passw0rd2'}, headers=H); self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(c.get('/api/datasets').status_code, 200)
        self.assertEqual(a.post('/api/users/update', json={'username': 'newuser', 'active': False}, headers=H).status_code, 200)
        self.assertEqual(c.get('/api/datasets').status_code, 401)
        self.assertTrue({'user_add', 'password_change', 'user_update'} <= set(self.action_names()))

    def test_oq_acc_03_last_admin_protected(self):
        a = self.client('admin1')
        self.assertEqual(a.post('/api/users/update', json={'username': 'admin1', 'active': False}, headers=H).status_code, 400)
        self.assertEqual(a.post('/api/users/update', json={'username': 'admin1', 'role': 'viewer'}, headers=H).status_code, 400)

    def test_oq_acc_04_account_lock_and_unlock(self):
        c = self.client()
        for _ in range(5): c.post('/api/login', json={'username': 'ivanov', 'password': 'bad'}, headers=H)
        self.assertIn('account_locked', self.action_names())
        c2 = self.client(app=oot_web.create_app(self.dir))
        self.assertEqual(c2.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H).status_code, 429)
        oot_db.unlock_user(self.dir, 'ivanov')
        self.assertEqual(c2.post('/api/login', json={'username': 'ivanov', 'password': PW}, headers=H).status_code, 200)


class PasswordSessionTests(Base):
    def test_oq_pwd_01_policy(self):
        for bad in ('Short1!', 'alllowercaseonly', 'ALLUPPERCASE123', '12345678901234', 'Ivanov!Pass1x'):
            with self.assertRaises(Exception, msg=bad): oot_db.set_password(self.dir, 'ivanov', bad)
        oot_db.set_password(self.dir, 'ivanov', 'Good#Passw0rd9')

    def test_oq_pwd_02_history_and_change(self):
        c = self.client('ivanov')
        self.assertEqual(c.post('/api/change_password', json={'old': PW, 'new': PW}, headers=H).status_code, 400)
        self.assertEqual(c.post('/api/change_password', json={'old': 'bad', 'new': 'Brand#New0pass'}, headers=H).status_code, 400)
        self.assertEqual(c.post('/api/change_password', json={'old': PW, 'new': 'Brand#New0pass'}, headers=H).status_code, 200)
        self.assertEqual(c.post('/api/change_password', json={'old': 'Brand#New0pass', 'new': PW}, headers=H).status_code, 400)

    def test_oq_pwd_03_change_ends_other_sessions(self):
        a, b = self.client('ivanov'), self.client('ivanov')
        self.assertEqual(a.post('/api/change_password', json={'old': PW, 'new': 'Brand#New0pass'}, headers=H).status_code, 200)
        self.assertEqual(a.get('/api/me').status_code, 200); self.assertEqual(b.get('/api/me').status_code, 401)

    def test_oq_pwd_04_expiry(self):
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute("UPDATE users SET pwd_changed_utc='2000-01-01T00:00:00+00:00' WHERE username='ivanov'"); db.commit(); db.close()
        c = self.client('ivanov'); self.assertTrue(c.get('/api/me').json()['must_change']); self.assertEqual(c.get('/api/datasets').status_code, 403)

    def test_oq_ses_01_idle_timeout(self):
        c = self.client('ivanov'); self.assertEqual(c.get('/api/me').status_code, 200)
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute('UPDATE sessions SET last_ts=?', (time.time() - 3600,)); db.commit(); db.close()
        self.assertEqual(c.get('/api/me').status_code, 401); self.assertIn('session_timeout', self.action_names())

    def test_oq_ses_02_deactivated_user_loses_session(self):
        c = self.client('ivanov'); oot_db.update_user(self.dir, 'ivanov', active=False); self.assertEqual(c.get('/api/me').status_code, 401)

    def test_oq_ses_03_token_not_stored_plain(self):
        c = self.client('ivanov'); tok = c.cookies['oot_session']
        with oot_db.open_store(self.dir) as s: hashes = [r[0] for r in s.conn.execute('SELECT token_hash FROM sessions')]
        self.assertNotIn(tok, hashes); self.assertTrue(all(len(h) == 64 for h in hashes))


class MigrationBackupTests(Base):
    def test_oq_mig_01_old_db_gets_baseline(self):
        d = Path(tempfile.mkdtemp())
        s = Store(d / 'oot.sqlite3'); s.save(None, 'Старый', 'P', 'u', 's', None, None, [(f'a{i}', float(i)) for i in range(8)], None, None)
        s.conn.executescript("""CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, pass_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'editor' CHECK(role IN ('viewer','editor')), active INTEGER NOT NULL DEFAULT 1, created_utc TEXT NOT NULL);
        CREATE TABLE revision_meta(revision_id INTEGER PRIMARY KEY REFERENCES revisions(id), saved_by TEXT NOT NULL);
        INSERT INTO revision_meta VALUES(1,'old');"""); s.conn.commit(); s.close()
        oot_db.init_db(d); oot_db.init_db(d)
        self.assertEqual(oot_db.verify_data(d)[0], [])
        with oot_db.open_store(d) as s:
            self.assertEqual(s.conn.execute('SELECT saved_by FROM revision_meta').fetchone()[0], 'old')
            self.assertIn('базовая линия', s.conn.execute('SELECT reason FROM revision_meta').fetchone()[0])
        self.assertEqual([r[4] for r in oot_db.audit_rows(d, 10)].count('schema_migrate'), 1)

    def test_oq_bak_01_backup_and_verify(self):
        self.save(self.client('ivanov'))
        t = self.dir / 'bk' / 'b.sqlite3'; digest = oot_db.backup_db(self.dir, t)
        self.assertEqual(len(digest), 64); self.assertTrue(oot_db.verify_backup(t)); self.assertEqual(oot_db.verify_data(self.dir)[0], [])
        b = bytearray(t.read_bytes()); b[-10] ^= 0xFF; t.write_bytes(bytes(b)); self.assertFalse(oot_db.verify_backup(t))

    def test_oq_rep_01_report_hash_traceable(self):
        c = self.client('ivanov'); r = self.save(c); x = c.post('/api/report', json={'revision_id': r['revision_id']}, headers=H)
        f = self.dir / 'rep.html'; f.write_bytes(x.content)
        digest, rows = oot_db.find_report_hash(self.dir, f)
        self.assertEqual((x.headers['x-report-sha256'], len(rows)), (digest, 1))
        f.write_bytes(x.content + b' '); self.assertEqual(oot_db.find_report_hash(self.dir, f)[1], [])


if __name__ == '__main__':
    unittest.main()

