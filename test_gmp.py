"""GMP-тесты OOT Web 1.0, часть 1: электронные подписи, версии, целостность. ID теста = ID в протоколе OQ."""
import unittest, sqlite3
import oot_db
from testutil import Base, H, PW


class SignatureTests(Base):
    def setUp(self):
        super().setUp()
        self.ed = self.client('ivanov'); self.ap = self.client('petrov'); self.r = self.save(self.ed); self.rid = self.r['revision_id']

    def test_oq_sig_01_full_flow(self):
        self.assertEqual(self.sign(self.ed, self.rid, 'performed', comment='расчёт выполнен').status_code, 200)
        self.assertEqual(self.sign(self.ap, self.rid, 'approved', comment='проверено').status_code, 200)
        d = self.ap.get(f'/api/revisions/{self.rid}').json()
        self.assertEqual([(s['meaning'], s['username'], s['full_name'], s['valid']) for s in d['signatures']],
                         [('performed', 'ivanov', 'Иванов Иван Иванович', True), ('approved', 'petrov', 'Петров Пётр Петрович', True)])
        self.assertEqual(d['signatures'][0]['data_hash'], d['data_hash'])
        t = self.ap.post('/api/report', json={'revision_id': self.rid}, headers=H).text
        self.assertIn('СОГЛАСОВАНА', t); self.assertIn('Петров Пётр Петрович', t); self.assertNotIn('НЕ СОГЛАСОВАНА', t)
        self.assertEqual(self.action_names().count('sign'), 2)

    def test_oq_sig_02_wrong_password_rejected(self):
        self.assertEqual(self.sign(self.ed, self.rid, 'performed', password='wrong').status_code, 403)
        self.assertEqual(self.ed.get(f'/api/revisions/{self.rid}').json()['signatures'], []); self.assertIn('sign_fail', self.action_names())

    def test_oq_sig_03_order_and_roles(self):
        self.assertEqual(self.sign(self.ap, self.rid, 'approved').status_code, 409)
        self.assertEqual(self.sign(self.ap, self.rid, 'performed').status_code, 403)
        self.assertEqual(self.sign(self.client('viewer1'), self.rid, 'performed').status_code, 403)
        self.assertEqual(self.sign(self.client('editor2'), self.rid, 'performed').status_code, 403)
        self.assertEqual(self.sign(self.ed, self.rid, 'approved').status_code, 403)
        self.assertEqual(self.sign(self.ed, self.rid, 'performed').status_code, 200)
        self.assertEqual(self.sign(self.ed, self.rid, 'performed').status_code, 409)
        self.assertEqual(self.sign(self.ed, self.rid, 'other').status_code, 400)

    def test_oq_sig_04_segregation_of_duties(self):
        self.sign(self.ed, self.rid, 'performed')
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute("UPDATE users SET role='approver' WHERE username='ivanov'"); db.commit(); db.close()
        r = self.ed.post('/api/sign', json={'revision_id': self.rid, 'meaning': 'approved', 'password': PW}, headers=H)
        self.assertEqual(r.status_code, 403); self.assertIn('Разделение обязанностей', r.json()['error'])

    def test_oq_sig_05_only_latest_version(self):
        self.save(self.ed, dataset_id=self.r['dataset_id'], base_seq=1, reason='правка')
        self.assertEqual(self.sign(self.ed, self.rid, 'performed').status_code, 409)

    def test_oq_sig_06_old_version_unchanged_by_new(self):
        self.sign(self.ed, self.rid, 'performed')
        r2 = self.save(self.ed, dataset_id=self.r['dataset_id'], base_seq=1, reason='правка')
        self.assertEqual(len(self.ed.get(f'/api/revisions/{self.rid}').json()['signatures']), 1)
        self.assertEqual(self.ed.get(f"/api/revisions/{r2['revision_id']}").json()['signatures'], [])


    def test_oq_int_01_tamper_data_detected(self):
        self.sign(self.ed, self.rid, 'performed')
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute('DROP TRIGGER observations_no_update')
        db.execute('UPDATE observations SET value=99 WHERE revision_id=? AND position=0', (self.rid,)); db.commit(); db.close()
        d = self.ed.get(f'/api/revisions/{self.rid}').json(); self.assertFalse(d['integrity_ok']); self.assertFalse(d['signatures'][0]['valid'])
        self.assertEqual(self.ap.post('/api/report', json={'revision_id': self.rid}, headers=H).status_code, 409)
        self.assertEqual(self.sign(self.ap, self.rid, 'approved').status_code, 409)
        self.assertTrue(any('контрольная сумма' in p for p in oot_db.verify_data(self.dir)[0]))
        self.assertIn('report_blocked', self.action_names())

    def test_oq_int_02_tamper_signature_detected(self):
        self.sign(self.ed, self.rid, 'performed')
        db = sqlite3.connect(oot_db.db_path(self.dir)); db.execute('DROP TRIGGER signatures_no_update')
        db.execute("UPDATE signatures SET full_name='Другой Человек'"); db.commit(); db.close()
        self.assertFalse(self.ed.get(f'/api/revisions/{self.rid}').json()['signatures'][0]['valid'])
        self.assertTrue(any('Подпись' in p for p in oot_db.verify_data(self.dir)[0]))

    def test_oq_int_03_immutable_triggers(self):
        self.sign(self.ed, self.rid, 'performed'); db = sqlite3.connect(oot_db.db_path(self.dir))
        for sql in ("UPDATE revisions SET title='x'", 'DELETE FROM revisions', 'UPDATE observations SET value=1', 'DELETE FROM observations',
                    "UPDATE revision_meta SET reason='x'", 'DELETE FROM revision_meta', "UPDATE signatures SET comment='x'", 'DELETE FROM signatures',
                    "UPDATE datasets SET name='x'", 'DELETE FROM datasets', "UPDATE audit_log SET detail='x'", 'DELETE FROM audit_log'):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql): db.execute(sql)
        db.close(); self.assertEqual(oot_db.verify_data(self.dir)[0], [])

    def test_oq_int_04_clean_verify(self):
        self.sign(self.ed, self.rid, 'performed'); self.sign(self.ap, self.rid, 'approved')
        problems, st = oot_db.verify_data(self.dir); self.assertEqual(problems, []); self.assertEqual((st['revisions'], st['signatures']), (1, 2))

    def test_oq_ver_01_reason_required_and_logged(self):
        did = self.r['dataset_id']
        self.assertEqual(self.ed.post('/api/save', json=self.payload(range(8), dataset_id=did, base_seq=1), headers=H).status_code, 400)
        self.assertEqual(self.ed.post('/api/save', json=self.payload(range(8), dataset_id=did, base_seq=1, reason=' '), headers=H).status_code, 400)
        self.assertEqual(self.ed.post('/api/save', json=self.payload(range(8), dataset_id=did, reason='правка'), headers=H).status_code, 400)
        x = self.save(self.ed, dataset_id=did, base_seq=1, reason='Уточнено значение серии 5'); self.assertEqual(x['seq'], 2)
        self.assertEqual(self.ed.get(f"/api/revisions/{x['revision_id']}").json()['reason'], 'Уточнено значение серии 5')
        self.assertTrue(any('reason=Уточнено значение серии 5' in r[5] for r in oot_db.audit_rows(self.dir, 50)))

    def test_oq_ver_02_save_is_atomic(self):
        n = len(oot_db.audit_rows(self.dir, 1000))
        p = self.payload(range(8), dataset_id=self.r['dataset_id'], name='Другое', base_seq=1, reason='тест')
        self.assertEqual(self.ed.post('/api/save', json=p, headers=H).status_code, 409)
        self.assertEqual(len(oot_db.audit_rows(self.dir, 1000)), n)
        with oot_db.open_store(self.dir) as s: self.assertEqual(s.conn.execute('SELECT COUNT(*) FROM revisions').fetchone()[0], 1)
        self.assertEqual(oot_db.verify_data(self.dir)[0], [])


if __name__ == '__main__':
    unittest.main()
