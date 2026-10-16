import unittest

import test_app
from montek.db import get_db
from montek.services import one


class RemovedFeaturesV014Tests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_removed_pages_and_actions_are_unavailable(self):
        for path in ('/diagnostic', '/guides', '/guides/1'):
            self.assertEqual(self.case.client.get(path).status_code, 404, path)
        for path, data in (('/diagnostic', {'repair_id': '1', 'danger': 'yes'}),
                           ('/guides/start', {'guide_key': 'accueil', 'repair_id': '1'}),
                           ('/guides/1', {'expected_step': '0', 'action': 'blocked'})):
            self.assertEqual(self.case.post(path, data).status_code, 404, path)
        with self.case.app.app_context():
            for table in ('diagnoses', 'guide_runs', 'tasks'):
                self.assertEqual(get_db().execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_workshop_pages_keep_only_technical_diagnosis(self):
        for path in ('/', '/tools', '/repairs/1', '/diagnostics', '/repairs/1/diagnosis'):
            response = self.case.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            html = response.get_data(as_text=True)
            self.assertNotIn('Prédiagnostic', html)
            self.assertNotIn('href="/diagnostic"', html)
            self.assertNotIn('href="/guides', html)
        html = self.case.client.get('/diagnostics').get_data(as_text=True)
        self.assertIn('/repairs/1/diagnosis', html)

    def test_retired_workflow_stages_do_not_change_history(self):
        with self.case.app.app_context():
            db = get_db()
            db.execute("UPDATE repairs SET prediagnostic_state='completed' WHERE id=1")
            db.commit()
        for stage in ('prediagnostic', 'both'):
            self.case.post('/repairs/1/workflow', {'stage': stage, 'action': 'skip'})
        with self.case.app.app_context():
            repair = one('repairs', 1)
            self.assertEqual(repair['prediagnostic_state'], 'completed')
            self.assertEqual(repair['diagnostic_state'], 'pending')


if __name__ == '__main__':
    unittest.main()
