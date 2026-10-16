import copy
import io
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import test_app as app_fixtures
import test_auth_v012 as account_fixtures
from montek.backup import export_data,restore_data
from montek.db import get_db
from montek.repair_diagnoses import initialize_diagnoses
from montek.services import one


class RepairDiagnosesTests(unittest.TestCase):
    def setUp(self):
        self.case=app_fixtures.MontekTests('runTest')
        self.case.setUp()
        self.app=self.case.app
        self.client=self.case.client

    def tearDown(self):
        self.case.tearDown()

    def save(self,report='Tests concluants',diagnostic_id='',revision='0',**fields):
        return self.case.post('/repairs/1/diagnosis',{'diagnosis':report,'diagnosis_id':str(diagnostic_id),
            'expected_revision':str(revision),**fields})

    def records(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute('SELECT * FROM repair_diagnoses ORDER BY id')]

    def test_new_reports_edit_independently_and_latest_compatibility_fields_stay_latest(self):
        self.assertEqual(self.save('Premier rapport',photos=self.case.photo_upload('red')).status_code,302)
        self.assertEqual(self.save('Second rapport',photos=self.case.photo_upload('blue')).status_code,302)
        first,second=self.records()
        self.assertEqual(self.save('Premier corrigé',first['id'],first['revision']).status_code,302)
        rows=self.records()
        self.assertEqual([row['report'] for row in rows],['Premier corrigé','Second rapport'])
        self.assertEqual([row['revision'] for row in rows],[2,1])
        with self.app.app_context():
            self.assertEqual(one('repairs',1)['diagnosis'],'Second rapport')
            self.assertEqual(one('repairs',1)['status'],'À diagnostiquer')
            self.assertEqual([row['diagnostic_id'] for row in get_db().execute('SELECT * FROM repair_photos ORDER BY id')],[first['id'],second['id']])
        new=self.client.get('/repairs/1/diagnosis?new=1').get_data(as_text=True)
        self.assertIn('name="diagnosis_id" value=""',new)
        self.assertNotIn('>Second rapport</textarea>',new)
        page=self.client.get('/repairs/1').get_data(as_text=True)
        self.assertIn('Premier corrigé',page)
        self.assertIn('Second rapport',page)
        self.assertIn('Nouveau diagnostic',page)

    def test_legacy_posts_target_latest_and_keep_three_old_fields_readable(self):
        self.save('Premier')
        self.save('Deuxième')
        response=self.case.post('/repairs/1/diagnosis',{'diagnosis':'Ancien client',
            'diagnosis_tests':'Mesure 1','diagnosis_action':'Remplacer'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(len(self.records()),2)
        self.assertEqual(self.records()[-1]['report'],'Mesure 1\n\nAncien client\n\nRemplacer')
        with self.app.app_context():
            repair=one('repairs',1)
            self.assertEqual((repair['diagnosis'],repair['diagnosis_tests'],repair['diagnosis_action']),('Ancien client','Mesure 1','Remplacer'))

    def test_stale_edit_returns_conflict_and_discards_uploaded_photo(self):
        self.save('Original')
        original=self.records()[0]
        self.save('Nouvelle mesure',original['id'],1)
        before=set(Path(self.app.config['UPLOAD_FOLDER']).iterdir())
        response=self.save('Écrasement ancien',original['id'],1,photos=self.case.photo_upload())
        self.assertEqual(response.status_code,409)
        self.assertIn('Écrasement ancien',response.get_data(as_text=True))
        self.assertEqual(self.records()[0]['report'],'Nouvelle mesure')
        self.assertEqual(set(Path(self.app.config['UPLOAD_FOLDER']).iterdir()),before)
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT count(*) FROM repair_photos').fetchone()[0],0)

    def test_reports_and_photos_cannot_be_selected_through_another_repair(self):
        self.save('Rapport privé',photos=self.case.photo_upload())
        self.case.post('/repairs/new',{'client':'Autre','model':'Pixel','problem':'Écran','due':'2030-01-01'})
        self.assertEqual(self.client.get('/repairs/2/diagnosis?diagnosis_id=1').status_code,404)
        self.assertEqual(self.case.post('/repairs/2/diagnosis',{'diagnosis':'Injecté','diagnosis_id':'1','expected_revision':'1'}).status_code,404)
        self.assertEqual(self.client.get('/repairs/2/diagnosis/photos/1').status_code,404)
        response=self.client.get('/repairs/1/diagnosis/photos/1?preview=1')
        self.assertEqual(response.status_code,200)
        response.close()
        self.assertEqual(self.records()[0]['report'],'Rapport privé')

    def test_cancelled_and_handed_over_reports_are_read_only(self):
        self.save('Rapport conservé')
        for status in ('Annulé','Remis'):
            with self.app.app_context():
                get_db().execute('UPDATE repairs SET status=? WHERE id=1',(status,))
                get_db().commit()
            self.case.post('/repairs/1/diagnosis',{'diagnosis':'Ancienne route interdite'})
            self.save('Ajout interdit')
            self.save('Modification interdite',1,1)
            page=self.client.get('/repairs/1/diagnosis?diagnosis_id=1').get_data(as_text=True)
            self.assertIn('readonly',page)
            self.assertNotIn('name="photos"',page)
            self.assertEqual([row['report'] for row in self.records()],['Rapport conservé'])

    def test_invalid_modern_revision_never_silently_replaces_a_report(self):
        self.save('Original')
        for revision in ('','-1','abc','1'*100,'2'):
            response=self.save('Injecté',1,revision)
            self.assertIn(response.status_code,(409,422))
        self.assertEqual(self.records()[0]['report'],'Original')

    def test_failed_event_rolls_back_report_and_cleans_all_new_files(self):
        self.save('Original')
        before=set(Path(self.app.config['UPLOAD_FOLDER']).iterdir())
        with patch('montek.repairs.event',side_effect=RuntimeError('simulated write failure')):
            with self.assertRaises(RuntimeError):
                self.save('Perdu',photos=self.case.photo_upload())
        self.assertEqual([row['report'] for row in self.records()],['Original'])
        self.assertEqual(set(Path(self.app.config['UPLOAD_FOLDER']).iterdir()),before)

    def test_multi_report_backup_preserves_photos_ids_author_and_revision(self):
        self.save('Premier',photos=self.case.photo_upload('red'))
        self.save('Second',photos=self.case.photo_upload('blue'))
        self.save('Premier corrigé',1,1)
        with self.app.app_context():
            payload=export_data()
            old_photos={row['photo'] for row in payload['tables']['repair_photos']}
            restore_data(copy.deepcopy(payload))
            rows=[dict(row) for row in get_db().execute('SELECT * FROM repair_diagnoses ORDER BY id')]
            self.assertEqual(rows,payload['tables']['repair_diagnoses'])
            photos=get_db().execute('SELECT * FROM repair_photos ORDER BY id').fetchall()
            self.assertEqual([photo['diagnostic_id'] for photo in photos],[1,2])
            self.assertTrue(all(photo['photo'] not in old_photos for photo in photos))
            self.assertFalse(get_db().execute('PRAGMA foreign_key_check').fetchall())
        for photo_id in (1,2):
            response=self.client.get(f'/repairs/1/diagnosis/photos/{photo_id}')
            self.assertEqual(response.status_code,200)
            response.close()

    def test_legacy_backup_generates_one_report_without_modifying_automatic_prediagnoses(self):
        self.save('Rapport technique',photos=self.case.photo_upload())
        with self.app.app_context():
            connection=get_db()
            connection.execute("INSERT INTO diagnoses(repair_id,symptom,answers,summary,estimate,created_at) VALUES(1,'Autre','{}','Historique automatique',0,'2026-10-10')")
            connection.commit()
            payload=export_data()
            payload['tables'].pop('repair_diagnoses')
            payload['tables']['repair_photos'][0].pop('diagnostic_id')
            payload['tables']['repairs'][0].update(diagnosis_tests='Mesure héritée',diagnosis_action='Conseil hérité')
            restore_data(payload)
            row=connection.execute('SELECT * FROM repair_diagnoses').fetchone()
            self.assertEqual(row['report'],'Mesure héritée\n\nRapport technique\n\nConseil hérité')
            self.assertIsNone(row['author_user_id'])
            self.assertEqual(connection.execute('SELECT diagnostic_id FROM repair_photos').fetchone()[0],row['id'])
            self.assertEqual(connection.execute('SELECT summary FROM diagnoses').fetchone()[0],'Historique automatique')

    def test_invalid_cross_repair_backup_links_fail_without_replacing_orphaning_data(self):
        self.save('Original',photos=self.case.photo_upload())
        self.case.post('/repairs/new',{'client':'Autre','model':'Pixel','problem':'Écran','due':'2030-01-01'})
        before=set(Path(self.app.config['UPLOAD_FOLDER']).iterdir())
        with self.app.app_context():
            for change in ({'repair_id':2},{'diagnostic_id':999}):
                payload=export_data()
                payload['tables']['repair_photos'][0].update(change)
                with self.assertRaises(ValueError):
                    restore_data(payload)
                self.assertEqual(get_db().execute('SELECT report FROM repair_diagnoses').fetchone()[0],'Original')
                self.assertEqual(set(Path(self.app.config['UPLOAD_FOLDER']).iterdir()),before)

    def test_deleting_repair_removes_reports_and_photos_but_keeps_client(self):
        self.save('Premier',photos=self.case.photo_upload('red'))
        self.save('Second',photos=self.case.photo_upload('blue'))
        with self.app.app_context():
            names=[row['photo'] for row in get_db().execute('SELECT * FROM repair_photos')]
        self.assertEqual(self.case.post('/repairs/1/delete',{'confirm_repair_id':'1'}).status_code,302)
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT count(*) FROM repair_diagnoses').fetchone()[0],0)
            self.assertEqual(get_db().execute('SELECT count(*) FROM repair_photos').fetchone()[0],0)
            self.assertEqual(get_db().execute('SELECT count(*) FROM clients').fetchone()[0],1)
            self.assertFalse(get_db().execute('PRAGMA foreign_key_check').fetchall())
        self.assertTrue(all(not (Path(self.app.config['UPLOAD_FOLDER'])/name).exists() for name in names))


class TechnicalDiagnosisMigrationTests(unittest.TestCase):
    def test_migration_adds_column_keeps_all_old_text_photos_and_is_idempotent(self):
        connection=sqlite3.connect(':memory:')
        self.addCleanup(connection.close)
        connection.row_factory=sqlite3.Row
        connection.executescript('''PRAGMA foreign_keys=ON;
            CREATE TABLE users(id INTEGER PRIMARY KEY);
            CREATE TABLE repairs(id INTEGER PRIMARY KEY,diagnosis TEXT,diagnosis_tests TEXT,diagnosis_action TEXT,created_at TEXT);
            CREATE TABLE repair_photos(id INTEGER PRIMARY KEY,repair_id INTEGER REFERENCES repairs(id),kind TEXT,photo TEXT,created_at TEXT);
            CREATE TABLE diagnoses(id INTEGER PRIMARY KEY,summary TEXT);
            INSERT INTO repairs VALUES(1,'Constat','Test','Action','2026-10-10T12:00:00');
            INSERT INTO repairs VALUES(2,'','','','2026-10-11T12:00:00');
            INSERT INTO repair_photos VALUES(1,1,'diagnosis','old-1.jpg','2026-10-10');
            INSERT INTO repair_photos VALUES(2,1,'diagnosis','old-2.jpg','2026-10-10');
            INSERT INTO repair_photos VALUES(3,2,'diagnosis','old-3.jpg','2026-10-11');
            INSERT INTO diagnoses VALUES(9,'Prédiagnostic inchangé');''')
        initialize_diagnoses(connection)
        initialize_diagnoses(connection)
        reports=connection.execute('SELECT * FROM repair_diagnoses ORDER BY id').fetchall()
        self.assertEqual([row['report'] for row in reports],['Test\n\nConstat\n\nAction',''])
        self.assertEqual([row['created_at'] for row in reports],['2026-10-10T12:00:00','2026-10-11T12:00:00'])
        photos=connection.execute('SELECT * FROM repair_photos ORDER BY id').fetchall()
        self.assertEqual([row['photo'] for row in photos],['old-1.jpg','old-2.jpg','old-3.jpg'])
        self.assertEqual([row['diagnostic_id'] for row in photos],[reports[0]['id'],reports[0]['id'],reports[1]['id']])
        self.assertEqual(connection.execute('SELECT summary FROM diagnoses').fetchone()[0],'Prédiagnostic inchangé')
        self.assertFalse(connection.execute('PRAGMA foreign_key_check').fetchall())


class TechnicianDiagnosisTests(unittest.TestCase):
    def test_technician_authorship_csrf_customer_isolation_and_foreign_backup_author(self):
        case=account_fixtures.AccountTests('runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        case.bootstrap()
        technician=case.member('tech')
        case.post('/repairs/new',{'client':'Client','model':'Pixel','problem':'Écran','due':'2030-01-01'})
        data={'diagnosis':'Test technicien','diagnosis_id':'','expected_revision':'0'}
        self.assertEqual(technician.post('/repairs/1/diagnosis',data=data).status_code,400)
        self.assertEqual(case.post('/repairs/1/diagnosis',data,client=technician).status_code,302)
        with case.app.app_context():
            row=get_db().execute('SELECT * FROM repair_diagnoses').fetchone()
            author_id=row['author_user_id']
            self.assertEqual(row['author_name'],'Member tech')
            own=export_data()
            restore_data(copy.deepcopy(own))
            self.assertEqual(get_db().execute('SELECT author_user_id FROM repair_diagnoses').fetchone()[0],author_id)
            foreign=copy.deepcopy(own)
            foreign['workshop_id']='e'*32
            restore_data(foreign)
            saved=get_db().execute('SELECT * FROM repair_diagnoses').fetchone()
            self.assertIsNone(saved['author_user_id'])
            self.assertEqual(saved['author_name'],'Member tech')
        with technician.session_transaction() as session:
            session['customer_mode']=True
        self.assertEqual(case.post('/repairs/1/diagnosis',data,client=technician).status_code,302)
        self.assertEqual(technician.get('/repairs/1/diagnosis?diagnosis_id=1').status_code,302)
        with case.app.app_context():
            self.assertEqual(get_db().execute('SELECT count(*) FROM repair_diagnoses').fetchone()[0],1)


if __name__=='__main__':
    unittest.main()
