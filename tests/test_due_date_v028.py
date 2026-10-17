"""Changing a promised date preserves the repair and rejects stale edits."""
from html import unescape
from html.parser import HTMLParser
import sqlite3
import unittest

from flask import template_rendered

from montek.db import get_db
from montek.services import STATUSES, create_repair
from tests import test_auth_v012 as accounts


OLD_DUE = '2030-04-10'
NEW_DUE = '2030-04-18'


class Inputs(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.inputs = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'input':
            self.inputs.append(dict(attrs))


class DueDateV028Tests(unittest.TestCase):
    tearDown = accounts.AccountTests.tearDown
    bootstrap = accounts.AccountTests.bootstrap
    create_member = accounts.AccountTests.create_member
    member = accounts.AccountTests.member
    login = accounts.AccountTests.login
    post = accounts.AccountTests.post

    def setUp(self):
        accounts.AccountTests.setUp(self)
        self.bootstrap()
        with self.app.app_context():
            self.repair_id = create_repair({'client': 'Date fixture', 'contact': '5145550107',
                'model': 'Date laptop', 'problem': 'Screen', 'accessories': 'Charger',
                'location': 'A3', 'due': OLD_DUE})
            db = get_db()
            db.execute("""UPDATE repairs SET estimated_price=14500,final_price=13000,
                diagnostic_paid=1,diagnostic_paid_at='2030-04-01T10:00:00+00:00',
                repair_paid=1,repair_paid_amount=13000,repair_paid_at='2030-04-01T11:00:00+00:00'
                WHERE id=?""", (self.repair_id,))
            db.commit()
        self.path = f'/repairs/{self.repair_id}/due'
        self.detail = f'/repairs/{self.repair_id}'

    def row(self):
        with self.app.app_context():
            return dict(get_db().execute('SELECT * FROM repairs WHERE id=?', (self.repair_id,)).fetchone())

    def history(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute(
                'SELECT * FROM events WHERE repair_id=? ORDER BY id', (self.repair_id,))]

    def change(self, client=None, **fields):
        return self.post(self.path, {'due': NEW_DUE, 'expected_due': OLD_DUE, **fields}, client=client)

    def capture(self, path):
        contexts = []
        def receive(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(receive, self.app):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return contexts[-1]

    def test_date_change_only_updates_due_and_records_one_history_entry(self):
        before = self.row()
        history = self.history()
        response = self.change()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.startswith(self.detail))
        self.assertEqual(self.row(), {**before, 'due': NEW_DUE})
        after_history = self.history()
        self.assertEqual(after_history[:-1], history)
        self.assertEqual(after_history[-1]['description'], f'Échéance modifiée : {OLD_DUE} → {NEW_DUE}')

    def test_saving_the_same_date_has_no_duplicate_history(self):
        before, history = self.row(), self.history()
        self.assertEqual(self.change(due=OLD_DUE).status_code, 302)
        self.assertEqual(self.row(), before)
        self.assertEqual(self.history(), history)

    def test_date_remains_editable_for_every_status_including_handed_over(self):
        for status in STATUSES:
            with self.subTest(status=status):
                with self.app.app_context():
                    get_db().execute('UPDATE repairs SET status=?,due=? WHERE id=?',
                        (status, OLD_DUE, self.repair_id))
                    get_db().commit()
                before = self.row()
                self.assertEqual(self.change().status_code, 302)
                self.assertEqual(self.row(), {**before, 'due': NEW_DUE})

    def test_missing_or_noncanonical_dates_cannot_change_the_repair(self):
        before, history = self.row(), self.history()
        for value in ('', '2030-02-30', '2030-4-18', '18/04/2030', '2030-04-18T10:00:00'):
            with self.subTest(value=value):
                response = self.change(due=value)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(self.row(), before)
                self.assertEqual(self.history(), history)
        self.assertEqual(self.post(self.path, {'expected_due': OLD_DUE}).status_code, 422)
        self.assertEqual(self.post(self.path, {'due': NEW_DUE}).status_code, 422)
        self.assertEqual(self.row(), before)
        self.assertEqual(self.change(due=' ' + NEW_DUE + ' ').status_code, 302)
        self.assertEqual(self.row(), {**before, 'due': NEW_DUE})

    def test_stale_date_returns_conflict_and_keeps_the_attempted_new_date(self):
        self.assertEqual(self.change().status_code, 302)
        before, history = self.row(), self.history()
        response = self.change(due='2030-05-03')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.row(), before)
        self.assertEqual(self.history(), history)
        inputs = Inputs(response.get_data(as_text=True)).inputs
        editor = next(field for field in inputs if field.get('id') == 'repair-due-date')
        self.assertEqual(editor.get('value'), '2030-05-03')

    def test_front_desk_and_manager_have_the_same_date_edit_right_as_admin(self):
        for role in ('front_desk', 'manager'):
            with self.subTest(role=role):
                client = self.member('date-' + role, role)
                response = self.change(client=client)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.row()['due'], NEW_DUE)
                self.assertEqual(self.change(client=client, due=OLD_DUE, expected_due=NEW_DUE).status_code, 302)

    def test_technician_sees_the_date_but_cannot_edit_it(self):
        tech = self.member('date-tech')
        before = self.row()
        response = tech.get(self.detail)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn(OLD_DUE, html)
        self.assertNotIn('id="repair-due-date"', html)
        self.assertEqual(self.change(client=tech).status_code, 403)
        self.assertEqual(self.row(), before)

    def test_detail_date_editor_has_label_current_value_and_stale_edit_guard(self):
        response = self.client.get(self.detail)
        self.assertEqual(response.status_code, 200)
        html = unescape(response.get_data(as_text=True))
        self.assertIn('for="repair-due-date"', html)
        self.assertIn('Date promise', html)
        self.assertIn('action="' + self.path + '"', html)
        inputs = Inputs(html).inputs
        editor = next(field for field in inputs if field.get('id') == 'repair-due-date')
        self.assertEqual((editor.get('name'), editor.get('type'), editor.get('value')), ('due', 'date', OLD_DUE))
        self.assertIn('required', editor)
        self.assertTrue(any(field.get('name') == 'expected_due' and field.get('value') == OLD_DUE for field in inputs))

    def test_missing_csrf_and_unknown_repair_are_rejected(self):
        before = self.row()
        self.assertEqual(self.client.post(self.path, data={'due': NEW_DUE, 'expected_due': OLD_DUE}).status_code, 400)
        self.assertEqual(self.post('/repairs/999999/due', {'due': NEW_DUE, 'expected_due': OLD_DUE}).status_code, 404)
        self.assertEqual(self.row(), before)

    def test_calendar_counts_and_due_list_filters_follow_the_new_date(self):
        self.assertEqual(self.change().status_code, 302)
        self.assertEqual(self.capture('/repairs?due=' + OLD_DUE)['active_repairs'], [])
        listing = self.capture('/repairs?due=' + NEW_DUE)['active_repairs']
        self.assertEqual([row['id'] for row in listing], [self.repair_id])
        days = {day['date']: day for week in self.capture('/calendar?month=2030-04')['weeks'] for day in week}
        self.assertEqual(days[OLD_DUE]['count'], 0)
        self.assertEqual(days[NEW_DUE]['count'], 1)

    def test_stale_legacy_edit_cannot_overwrite_new_date_status_or_other_information(self):
        self.assertEqual(self.change().status_code, 302)
        before, history = self.row(), self.history()
        response = self.post(self.detail + '/update', {'due': '2030-05-03', 'expected_due': OLD_DUE,
            'status': 'En réparation', 'expected_status': before['status'], 'model': 'Stale model',
            'location': 'Stale location', 'problem': 'Stale problem'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.row(), before)
        self.assertEqual(self.history(), history)

    def test_legacy_edit_accepts_current_expected_due_and_old_clients_without_it(self):
        response = self.post(self.detail + '/update', {'due': NEW_DUE, 'expected_due': OLD_DUE,
            'status': self.row()['status']})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row()['due'], NEW_DUE)
        self.assertEqual(self.history()[-1]['description'], f'Échéance modifiée : {OLD_DUE} → {NEW_DUE}')
        response = self.post(self.detail + '/update', {'due': OLD_DUE, 'status': self.row()['status']})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row()['due'], OLD_DUE)

    def test_history_failure_rolls_back_the_due_change(self):
        before, history = self.row(), self.history()
        with self.app.app_context():
            get_db().execute("""CREATE TRIGGER reject_due_event BEFORE INSERT ON events
                WHEN NEW.description LIKE 'Échéance modifiée : %'
                BEGIN SELECT RAISE(ABORT, 'simulated history failure'); END""")
            get_db().commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.change()
        self.assertEqual(self.row(), before)
        self.assertEqual(self.history(), history)


if __name__ == '__main__':
    unittest.main()
