"""Общий каркас тестов OOT Web 1.0."""
import unittest, tempfile
from pathlib import Path
import httpx
import oot_web, oot_db

H = {'X-Requested-With': 'oot'}
PW = 'Str0ng!Passw0rd'
USERS = [('ivanov', 'editor', 'Иванов Иван Иванович'), ('petrov', 'approver', 'Петров Пётр Петрович'),
         ('viewer1', 'viewer', ''), ('admin1', 'admin', 'Админов А.А.'), ('editor2', 'editor', 'Сидоров Сергей Сергеевич')]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name)
        self.app = oot_web.create_app(self.dir)
        for u, role, fn in USERS:
            oot_db.add_user(self.dir, u, PW, role, fn, temporary=False)

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, user=None, app=None, password=PW):
        c = httpx.Client(transport=httpx.WSGITransport(app=app or self.app), base_url='http://t')
        if user:
            r = c.post('/api/login', json={'username': user, 'password': password}, headers=H)
            self.assertEqual(r.status_code, 200, r.text)
        return c

    def rows(self, vals):
        return [[f'S{i}', v] for i, v in enumerate(vals)]

    def payload(self, vals, **kw):
        d = {'dataset_id': None, 'name': 'Набор', 'title': 'P', 'unit': 'шт.', 'method': 's', 'lower': '', 'upper': '',
             'rows': self.rows(vals), 'window_from': '', 'window_to': ''}
        d.update(kw)
        return d

    def save(self, c, vals=range(8), **kw):
        r = c.post('/api/save', json=self.payload(vals, **kw), headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def sign(self, c, rid, meaning, password=PW, comment=''):
        return c.post('/api/sign', json={'revision_id': rid, 'meaning': meaning, 'password': password, 'comment': comment}, headers=H)

    def actions(self, limit=500):
        return [(r[4], r[2]) for r in reversed(oot_db.audit_rows(self.dir, limit))]

    def action_names(self):
        return [a for a, _ in self.actions()]
