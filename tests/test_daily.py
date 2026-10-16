import tempfile
import sqlite3
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from flask import template_rendered

from montek import create_app
from montek.auth import init_auth_schema
from montek.daily import bp, daily_summary, init_daily_schema, workshop_day
from montek.db import get_db


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test", "AUTH_REQUIRED": True,
            "DATABASE": str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER": str(Path(self.temp.name)/"photos"), "WORKSHOP_TIMEZONE": "America/Toronto"})
        # The module can also be exercised in isolation from application wiring.
        if "daily" not in self.app.blueprints:
            self.app.register_blueprint(bp)
        with self.app.app_context():
            connection = get_db()
            init_auth_schema(connection)
            init_daily_schema(connection)
            for user_id, name, role in ((1, "Admin", "admin"), (2, "Admin B", "admin"),
                                       (3, "Technicien A", "technician"), (4, "Technicien B", "technician")):
                connection.execute("""INSERT INTO users(id,name,username,password_hash,role,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?)""", (user_id, name, f"user{user_id}", "test-unused", role, "2026-10-10", "2026-10-10"))
            connection.commit()
        self.client = self.app.test_client()
        self.sign_in(1)
        self.day_patch = patch("montek.daily.workshop_day", return_value="2026-10-10")
        self.day_mock = self.day_patch.start()

    def tearDown(self):
        self.day_patch.stop()
        self.temp.cleanup()

    def sign_in(self, user_id):
        with self.client.session_transaction() as state:
            state.clear()
            state.update(user_id=user_id, auth_version=1, csrf_token="csrf")

    def post(self, url, data=None, json=False):
        return self.client.post(url, data={"csrf_token": "csrf", **(data or {})},
            headers={"Accept": "application/json"} if json else {})

    def add(self, title="Ouvrir l’atelier", assigned=None, weekdays=None):
        data = {"title": title, "assigned_user_id": str(assigned) if assigned else ""}
        if weekdays is not None:
            data.update(weekdays=[str(day) for day in weekdays], weekdays_configured="1")
        response = self.post("/daily/new", data)
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            return get_db().execute("SELECT max(id) FROM daily_templates").fetchone()[0]

    def check(self, task_id, done="1", day="2026-10-10"):
        return self.post(f"/daily/{task_id}/check", {"done": done, "work_date": day}, json=True)

    def count(self):
        with self.app.app_context():
            return get_db().execute("SELECT count(*) FROM daily_completions").fetchone()[0]

    def render_context(self):
        values = []
        def capture(sender, template, context, **extra):
            values.append(context)
        template_rendered.connect(capture, self.app)
        try:
            response = self.client.get("/daily")
        finally:
            template_rendered.disconnect(capture, self.app)
        self.assertEqual(response.status_code, 200)
        return response, values[-1]

    def test_check_is_idempotent_and_uses_authenticated_actor(self):
        task = self.add()
        self.sign_in(3)
        first = self.check(task)
        second = self.check(task)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.count(), 1)
        self.assertEqual(second.json["remaining"], 0)
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM daily_completions").fetchone()
            self.assertEqual(row["done_by"], 3)
        self.assertEqual(self.check(task, "0").status_code, 200)
        self.assertEqual(self.check(task, "0").status_code, 200)
        self.assertEqual(self.count(), 0)

    def test_next_day_resets_without_creating_missed_days(self):
        task = self.add()
        self.check(task)
        self.day_mock.return_value = "2026-10-13"
        _, context = self.render_context()
        self.assertEqual(context["daily"]["done"], 0)
        self.assertEqual(context["daily"]["remaining"], 1)
        self.assertEqual(self.count(), 1)
        self.check(task, day="2026-10-13")
        with self.app.app_context():
            dates = [row[0] for row in get_db().execute("SELECT work_date FROM daily_completions ORDER BY work_date")]
        self.assertEqual(dates, ["2026-10-10", "2026-10-13"])

    def test_stale_day_does_not_complete_new_day(self):
        task = self.add()
        self.day_mock.return_value = "2026-10-11"
        response = self.check(task)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json["refresh"])
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.check(task, day="2040-01-01").status_code, 409)
        self.assertEqual(self.count(), 0)

    def test_midnight_during_lock_wait_does_not_save_previous_day(self):
        task = self.add()
        self.day_mock.side_effect = ["2026-10-10", "2026-10-11"]
        response = self.check(task)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["date"], "2026-10-11")
        self.assertEqual(self.count(), 0)

    def test_assignment_change_before_write_is_rechecked(self):
        import montek.daily as module
        task = self.add()
        self.sign_in(3)
        original = module._template
        calls = []
        def reassign_between_reads(template_id):
            row = original(template_id)
            calls.append(template_id)
            if len(calls) == 1:
                get_db().execute("UPDATE daily_templates SET assigned_user_id=4 WHERE id=?", (template_id,))
                get_db().commit()
            return row
        with patch("montek.daily._template", side_effect=reassign_between_reads):
            self.assertEqual(self.check(task).status_code, 403)
        self.assertEqual(self.count(), 0)

    def test_technician_sees_all_team_tasks_but_checks_only_assigned_or_shared(self):
        shared = self.add("Tâche équipe")
        mine = self.add("Tâche technicien A", 3)
        other = self.add("Tâche technicien B", 4)
        self.sign_in(3)
        response, context = self.render_context()
        self.assertEqual([row["id"] for row in context["daily"]["items"]], [shared, mine, other])
        self.assertFalse(next(row for row in context["daily"]["items"] if row["id"]==other)["can_work"])
        self.assertNotIn(b"G\xc3\xa9rer les r\xc3\xa9p\xc3\xa9titions", response.data)
        self.assertEqual(self.check(other).status_code, 403)
        self.assertEqual(self.check(mine).status_code, 200)
        self.assertEqual(self.check(shared).status_code, 200)
        self.assertEqual(self.count(), 2)

    def test_second_administrator_can_manage_and_check_all(self):
        task = self.add(assigned=4)
        self.sign_in(2)
        _, context = self.render_context()
        self.assertTrue(context["daily_management"])
        self.assertEqual(context["daily"]["total"], 1)
        self.assertEqual(self.check(task).status_code, 200)
        self.assertEqual(self.post(f"/daily/{task}/edit", {"title": "Fermer l’atelier", "assigned_user_id": "3"}).status_code, 302)
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM daily_templates WHERE id=?", (task,)).fetchone()
            self.assertEqual(row["title"], "Fermer l’atelier")
            self.assertEqual(row["assigned_user_id"], 3)
            self.assertEqual(row["created_by"], 1)

    def test_technician_cannot_change_template_or_assignment(self):
        task = self.add()
        self.sign_in(3)
        for url, data in (("/daily/new", {"title": "Intrusion"}),
                          (f"/daily/{task}/edit", {"title": "Intrusion", "assigned_user_id": "3"}),
                          (f"/daily/{task}/archive", {"active": "0"})):
            self.assertEqual(self.post(url, data).status_code, 403)
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM daily_templates").fetchone()
            self.assertEqual(row["title"], "Ouvrir l’atelier")
            self.assertEqual(row["active"], 1)

    def test_archive_preserves_history_and_reactivate_has_today_state(self):
        task = self.add()
        self.check(task)
        self.assertEqual(self.post(f"/daily/{task}/archive", {"active": "0"}).status_code, 302)
        self.assertEqual(self.check(task).status_code, 404)
        _, context = self.render_context()
        self.assertEqual(context["daily"]["total"], 0)
        self.assertEqual(len(context["archived_daily"]), 1)
        self.assertEqual(self.count(), 1)
        self.post(f"/daily/{task}/archive", {"active": "1"})
        _, context = self.render_context()
        self.assertEqual(context["daily"]["done"], 1)

    def test_disabled_assignee_cannot_be_selected(self):
        with self.app.app_context():
            get_db().execute("UPDATE users SET active=0 WHERE id=4")
            get_db().commit()
        for assigned in ("4", "999", "x", "-1", "99999999999999999999"):
            self.post("/daily/new", {"title": "Tâche refusée", "assigned_user_id": assigned})
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM daily_templates").fetchone()[0], 0)

    def test_huge_template_id_returns_not_found(self):
        self.assertEqual(self.check(999999999999999999999).status_code, 404)

    def test_done_state_must_be_explicit_and_csrf_valid(self):
        task = self.add()
        for done in ("", "true", "2", "-1"):
            self.assertEqual(self.check(task, done).status_code, 400)
        response = self.client.post(f"/daily/{task}/check", data={"done": "1", "work_date": "2026-10-10"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.count(), 0)

    def test_no_javascript_post_returns_to_daily(self):
        task = self.add()
        response = self.post(f"/daily/{task}/check", {"done": "1", "work_date": "2026-10-10"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/daily"))
        self.assertEqual(self.count(), 1)

    def test_customer_summary_does_not_expose_daily_tasks(self):
        self.add("Private workshop task")
        with self.app.test_request_context("/"):
            from flask import session
            session["customer_mode"] = True
            summary = daily_summary()
            self.assertEqual(summary["items"], [])
            self.assertEqual(summary["remaining"], 0)

    def test_workshop_midnight_uses_timezone_instead_of_utc(self):
        with self.app.app_context(), patch("montek.daily.datetime", wraps=datetime) as clock:
            before = datetime(2026, 10, 11, 3, 59, tzinfo=timezone.utc)
            clock.now.side_effect = lambda tz: before.astimezone(tz)
            self.assertEqual(workshop_day(), "2026-10-10")
            after = datetime(2026, 10, 11, 4, 0, tzinfo=timezone.utc)
            clock.now.side_effect = lambda tz: after.astimezone(tz)
            self.assertEqual(workshop_day(), "2026-10-11")

    def test_repeat_only_on_selected_weekdays(self):
        task = self.add("Commande de pièces", weekdays=[0, 3])
        for day, expected in (("2026-10-10", 0), ("2026-10-12", 1),
                              ("2026-10-15", 1), ("2026-10-16", 0), ("2026-10-18", 0)):
            self.day_mock.return_value = day
            _, context = self.render_context()
            self.assertEqual(context["daily"]["total"], expected, day)
            self.assertEqual([row["id"] for row in context["active_daily"]], [task])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT weekday_mask FROM daily_templates").fetchone()[0], 9)

    def test_selected_repeat_completions_are_independent_and_history_is_kept(self):
        task = self.add(weekdays=[0, 3])
        self.day_mock.return_value = "2026-10-12"
        self.assertEqual(self.check(task, day="2026-10-12").status_code, 200)
        self.day_mock.return_value = "2026-10-15"
        _, context = self.render_context()
        self.assertEqual(context["daily"]["remaining"], 1)
        self.assertEqual(self.check(task, day="2026-10-15").status_code, 200)
        self.post(f"/daily/{task}/edit", {"title": "Nouvelle répétition", "weekdays_configured": "1", "weekdays": ["4"]})
        self.assertEqual(self.check(task, "0", day="2026-10-15").status_code, 409)
        self.assertEqual(self.count(), 2)

    def test_cannot_check_an_unscheduled_day(self):
        task = self.add(weekdays=[0, 3])
        for user_id in (1, 3):
            self.sign_in(user_id)
            response = self.check(task)
            self.assertEqual(response.status_code, 409)
            self.assertTrue(response.json["refresh"])
            self.assertEqual(self.count(), 0)

    def test_schedule_change_before_write_is_rechecked(self):
        import montek.daily as module
        task = self.add()
        original = module._template
        calls = []
        def reschedule_between_reads(template_id):
            row = original(template_id)
            calls.append(template_id)
            if len(calls) == 1:
                get_db().execute("UPDATE daily_templates SET weekday_mask=1 WHERE id=?", (template_id,))
                get_db().commit()
            return row
        with patch("montek.daily._template", side_effect=reschedule_between_reads):
            response = self.check(task)
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.count(), 0)

    def test_invalid_or_empty_days_do_not_create_a_task(self):
        for selected in ([], ["-1"], ["7"], ["x"], ["0", "0"], ["0", "01"]):
            self.post("/daily/new", {"title": "Refusée", "weekdays_configured": "1", "weekdays": selected})
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM daily_templates").fetchone()[0], 0)

    def test_legacy_create_repeats_every_day_and_legacy_edit_keeps_selected_days(self):
        everyday = self.add()
        selected = self.add(weekdays=[1, 6])
        self.post(f"/daily/{selected}/edit", {"title": "Titre corrigé"})
        with self.app.app_context():
            masks = dict(get_db().execute("SELECT id,weekday_mask FROM daily_templates"))
            self.assertEqual(masks[everyday], 127)
            self.assertEqual(masks[selected], 66)

    def test_management_can_edit_templates_even_when_not_due_today_or_paused(self):
        task = self.add("Nettoyer les établis", weekdays=[0, 3])
        response, context = self.render_context()
        self.assertEqual(context["daily"]["total"], 0)
        html = response.get_data(as_text=True)
        self.assertIn(f'/daily/{task}/edit', html)
        self.assertIn("Lun · Jeu", html)
        self.assertIn('name="weekdays" value="3" checked', html)
        self.post(f"/daily/{task}/archive", {"active": "0"})
        response, context = self.render_context()
        self.assertEqual(len(context["archived_daily"]), 1)
        self.assertIn(f'/daily/{task}/edit', response.get_data(as_text=True))
        self.post(f"/daily/{task}/edit", {"title": "Nettoyage vendredi", "weekdays_configured": "1", "weekdays": ["4"]})
        with self.app.app_context():
            row = get_db().execute("SELECT weekday_mask,active FROM daily_templates").fetchone()
            self.assertEqual(tuple(row), (16, 0))

    def test_legacy_schema_migrates_existing_repeat_and_completion_idempotently(self):
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("""CREATE TABLE daily_templates(id INTEGER PRIMARY KEY,title TEXT NOT NULL,
                assigned_user_id INTEGER,created_by INTEGER,active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""")
            connection.execute("INSERT INTO daily_templates(id,title,created_at,updated_at) VALUES(5,'Ancienne tâche','2026-10-10','2026-10-10')")
            init_daily_schema(connection)
            connection.execute("INSERT INTO daily_completions VALUES(5,'2026-10-10',NULL,'2026-10-10')")
            connection.commit()
            init_daily_schema(connection)
            self.assertEqual(connection.execute("SELECT weekday_mask FROM daily_templates WHERE id=5").fetchone()[0], 127)
            self.assertEqual(connection.execute("SELECT count(*) FROM daily_completions").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE daily_templates SET weekday_mask=0")
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
