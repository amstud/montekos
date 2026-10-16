import copy
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from montek import create_app
from montek.backup import export_data, restore_data
from montek.db import get_db
from montek.pickup import local_now
from montek.services import create_repair, one, pickup_history
from montek.services import prepare_message


class PickupV015Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "pickup-test",
                               "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
                               "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")})
        with self.app.app_context():
            db = get_db()
            self.user_id = db.execute("""INSERT INTO users(name,username,email,password_hash,role,active,created_at,updated_at)
                VALUES('Alex Atelier','alex','alex@example.test','unused','technician',1,'2026-01-01','2026-01-01')""").lastrowid
            db.commit()
            self.repair_id = create_repair({"client": "Jamie", "contact": "jamie@example.test", "model": "iPhone 14",
                                            "problem": "Écran", "accessories": "", "location": "Prêt à remettre", "due": "2026-12-01"})
            db.execute("UPDATE repairs SET status='Prêt',final_price=14900,ready_at='2026-01-01T08:00:00-05:00' WHERE id=?", (self.repair_id,))
            db.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as state:
            state.update(user_id=self.user_id, auth_version=1, csrf_token="pickup-csrf")
        self.path = f"/repairs/{self.repair_id}/pickup-contact"

    def tearDown(self):
        self.temp.cleanup()

    def post(self, data=None):
        return self.client.post(self.path, data={"csrf_token": "pickup-csrf", "kind": "call_out", "outcome": "answered", **(data or {})})

    def contacts(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute("SELECT * FROM pickup_contacts WHERE repair_id=? ORDER BY id", (self.repair_id,))]

    def summary(self):
        with self.app.app_context():
            return pickup_history(one("repairs", self.repair_id))[1]

    def set_status(self, status):
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET status=? WHERE id=?", (status, self.repair_id))
            get_db().commit()

    def test_ready_proposes_message_without_recording_contact(self):
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertIn("Préparer le message", html)
        self.assertIn("À prévenir", html)
        self.assertIn(f"repair_id={self.repair_id}", html)
        self.client.get(f"/messages?repair_id={self.repair_id}&kind=pret")
        self.assertEqual(self.contacts(), [])

    def test_ready_message_uses_final_tax_inclusive_price_and_large_identifier(self):
        with self.app.app_context():
            repair=dict(one("repairs",self.repair_id))
            repair["id"]=10000
            fr=prepare_message(repair,"pret","fr")
            en=prepare_message(repair,"pret","en")
        self.assertIn("149,00 $",fr)
        self.assertIn("taxes comprises",fr)
        self.assertIn("149.00 CAD",en)
        self.assertIn("including taxes",en)
        self.assertIn("#10000",fr)

    def test_followup_controls_and_record_labels_are_translated(self):
        self.post({"outcome":"unanswered"})
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        html=self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertIn("Customer follow-up",html)
        self.assertIn("Outgoing call · no answer",html)
        self.assertIn("Prepare message",html)
        self.assertIn("Contact needed",html)

    def test_outgoing_call_has_actor_timestamp_outcome_and_no_false_notification(self):
        response = self.post({"outcome": "unanswered", "notes": "Messagerie, rappeler demain"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("#pickup-followup"))
        record = self.contacts()[0]
        self.assertEqual((record["kind"], record["outcome"], record["creator_user_id"], record["created_by"]),
                         ("call_out", "unanswered", self.user_id, "Alex Atelier"))
        self.assertIn("-04:00", record["contact_at"])
        self.assertFalse(self.summary()["notified"])
        self.assertEqual(self.summary()["last_call"]["description"], "Appel effectué · sans réponse")

    def test_incoming_call_and_message_are_explicitly_recorded_and_escaped(self):
        self.assertEqual(self.post({"kind": "call_in", "notes": "<script>alert(1)</script>"}).status_code, 302)
        self.assertEqual(self.post({"kind": "message", "channel": "email", "notes": "Client prévenu"}).status_code, 302)
        self.assertEqual([r["kind"] for r in self.contacts()], ["call_in", "message"])
        self.assertTrue(self.summary()["notified"])
        self.assertEqual(self.summary()["last_call"]["kind"], "call_in")
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_promised_pickup_persists_through_calls_and_cancellation_is_logged(self):
        self.post({"promised_at": "2026-12-01T17:30"})
        self.assertEqual(self.summary()["promised_at"], "2026-12-01T17:30:00-05:00")
        self.post({"kind": "call_in"})
        self.assertEqual(self.summary()["promised_at"], "2026-12-01T17:30:00-05:00")
        self.assertEqual(self.post({"kind": "plan", "clear_promise": "yes"}).status_code, 302)
        self.assertEqual(self.summary()["promised_at"], "")
        records = self.contacts()
        self.assertEqual(records[0]["promised_at"], "2026-12-01T17:30:00-05:00")
        self.assertEqual((records[-1]["promise_updated"], records[-1]["promised_at"]), (1, ""))

    def test_ready_to_handed_over_preserves_readonly_history(self):
        self.post({"notes": "Il vient demain"})
        self.set_status("Remis")
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertIn("Il vient demain", html)
        self.assertNotIn(f'action="{self.path}"', html)
        self.assertNotIn("Préparer le message", html)
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(len(self.contacts()), 1)

    def test_nonready_and_stale_status_reject_contact_atomically(self):
        for status in ("À diagnostiquer", "En attente de pièces", "En réparation", "Remis"):
            self.set_status(status)
            response = self.post()
            self.assertEqual(response.status_code, 409)
            self.assertEqual(self.contacts(), [])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM events WHERE description LIKE 'Appel%' ").fetchone()[0], 0)

    def test_invalid_contact_input_preserves_journal_and_renders_recoverable_form(self):
        with self.app.app_context():
            future = (local_now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        values = ({"kind": "fake"}, {"outcome": "fake"}, {"kind": "message", "channel": "fax"},
                  {"notes": "n" * 2001}, {"notes": "N\x00T"}, {"contact_at": future}, {"contact_at": "2025-01-01T10:00"},
                  {"promised_at": "bad"}, {"promised_at": "2026-03-08T02:30"}, {"kind": "plan"},
                  {"kind": "plan", "clear_promise": "yes", "promised_at": "2026-12-01T17:30"})
        for data in values:
            with self.subTest(data=data):
                response = self.post(data)
                self.assertEqual(response.status_code, 422)
                self.assertIn('role="alert"', response.get_data(as_text=True))
                self.assertEqual(self.contacts(), [])

    def test_csrf_logged_out_and_customer_mode_cannot_add_calls(self):
        self.assertEqual(self.post({"csrf_token": "bad"}).status_code, 400)
        with self.client.session_transaction() as state:
            state["customer_mode"] = True
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.contacts(), [])
        with self.client.session_transaction() as state:
            state.clear()
            state["csrf_token"] = "pickup-csrf"
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.contacts(), [])

    def test_reopened_ready_cycle_needs_new_notification_but_keeps_history(self):
        self.post()
        self.assertTrue(self.summary()["notified"])
        with self.app.app_context():
            newer = (local_now() + timedelta(seconds=2)).isoformat(timespec="seconds")
            get_db().execute("UPDATE repairs SET ready_at=? WHERE id=?", (newer, self.repair_id))
            get_db().commit()
        self.assertFalse(self.summary()["notified"])
        self.assertIsNone(self.summary()["last_call"])
        self.assertEqual(len(self.contacts()), 1)

    def test_status_ready_redirects_to_followup_and_sets_cycle_timestamp(self):
        self.set_status("En réparation")
        response = self.client.post(f"/repairs/{self.repair_id}/status", data={"csrf_token": "pickup-csrf",
            "status": "Prêt", "expected_status": "En réparation", "return_to": "/repairs"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, f"/repairs/{self.repair_id}#pickup-followup")
        with self.app.app_context():
            self.assertTrue(one("repairs", self.repair_id)["ready_at"])
            self.assertEqual(get_db().execute("PRAGMA user_version").fetchone()[0], 27)

    def test_backup_roundtrip_keeps_contact_actor_and_legacy_import_is_supported(self):
        self.post({"kind": "call_in", "promised_at": "2026-12-01T15:00"})
        original = self.contacts()
        with self.app.app_context():
            payload = export_data()
            restore_data(copy.deepcopy(payload))
        self.assertEqual(self.contacts(), original)
        legacy = copy.deepcopy(payload)
        legacy["tables"].pop("pickup_contacts")
        for repair in legacy["tables"]["repairs"]:
            repair.pop("ready_at")
        with self.app.app_context():
            restore_data(legacy)
            self.assertEqual(one("repairs", self.repair_id)["ready_at"], "")
        self.assertEqual(self.contacts(), [])

    def test_foreign_backup_unlinks_account_but_retains_recorded_name(self):
        self.post()
        with self.app.app_context():
            payload = export_data()
            payload["workshop_id"] = "a" * 32
            restore_data(payload)
        record = self.contacts()[0]
        self.assertIsNone(record["creator_user_id"])
        self.assertEqual(record["created_by"], "Alex Atelier")

    def test_invalid_backup_contact_does_not_replace_customer_data(self):
        self.post()
        original = self.contacts()
        with self.app.app_context():
            payload = export_data()
            for key, value in (("kind", "fake"), ("channel", "fax"), ("promised_at", "bad"), ("repair_id", 999999)):
                data = copy.deepcopy(payload)
                data["tables"]["pickup_contacts"][0][key] = value
                with self.assertRaises(ValueError):
                    restore_data(data)
        self.assertEqual(self.contacts(), original)

    def test_summary_uses_workshop_timezone_for_recorded_call_dates(self):
        self.post({"contact_at": "2026-10-01T12:45:00+00:00"})
        self.assertEqual(self.summary()["last_call"]["display_at"], "2026-10-01T08:45:00-04:00")


if __name__ == "__main__":
    unittest.main()
