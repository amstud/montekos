"""Selected weekdays survive restore, while old backups retain daily repetition."""
import copy
import unittest

import test_auth_v012
from montek.backup import export_data, restore_data
from montek.db import get_db


class RecurrenceBackupTests(unittest.TestCase):
    def setUp(self):
        self.accounts = test_auth_v012.AccountTests()
        self.accounts.setUp()
        self.accounts.bootstrap()
        self.app = self.accounts.app
        self.accounts.post('/daily/new', {'title': 'Lundi et jeudi', 'weekdays_configured': '1', 'weekdays': ['0', '3']})

    def tearDown(self):
        self.accounts.tearDown()

    def test_selected_days_roundtrip_and_legacy_everyday_default(self):
        with self.app.app_context():
            payload = export_data()
            self.assertEqual(payload['tables']['daily_templates'][0]['weekday_mask'], 9)
            restore_data(copy.deepcopy(payload))
            self.assertEqual(get_db().execute('SELECT weekday_mask FROM daily_templates').fetchone()[0], 9)
            payload['tables']['daily_templates'][0].pop('weekday_mask')
            restore_data(payload)
            self.assertEqual(get_db().execute('SELECT weekday_mask FROM daily_templates').fetchone()[0], 127)

    def test_invalid_days_restore_is_atomic(self):
        with self.app.app_context():
            payload = export_data()
            for value in (0, 128, -1, True, '9', None):
                with self.subTest(value=value):
                    malformed = copy.deepcopy(payload)
                    malformed['tables']['daily_templates'][0]['weekday_mask'] = value
                    with self.assertRaises(ValueError):
                        restore_data(malformed)
                    self.assertEqual(get_db().execute('SELECT weekday_mask FROM daily_templates').fetchone()[0], 9)
