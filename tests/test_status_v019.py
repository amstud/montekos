from tests.photo_fixtures import device_photo
import tempfile
import unittest
from pathlib import Path

from montek import create_app
from montek.db import get_db
from montek.services import STATUSES, one


class RepairStatusV019Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True, "AUTH_REQUIRED": True, "SKIP_DEFAULT_ACCOUNTS": True,
            "SECRET_KEY": "status-v019-test",
            "DATABASE": str(Path(self.temp.name) / "status.sqlite"),
            "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos"),
        })
        self.client = self.app.test_client()
        self.client.get("/account/setup")
        self.assertEqual(self.post("/account/setup", {
            "name": "Test Admin", "username": "admin", "email": "admin@example.test",
            "password": "test-passphrase", "password_confirm": "test-passphrase",
        }).status_code, 302)
        self.assertEqual(self.post("/repairs/new", {
            "client": "Alex", "model": "Portable", "problem": "Ne charge pas",
            "location": "A1", "due": "2030-01-01",
        }).status_code, 302)

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, values=None, client=None):
        client = client or self.client
        values=dict(values or {})
        if path=="/repairs/new" and "photo" not in values:
            values["photo"]=device_photo()
        with client.session_transaction() as saved:
            token = saved["csrf_token"]
        return client.post(path, data={**(values or {}), "csrf_token": token})

    def change(self, status, expected, client=None, **fields):
        return self.post("/repairs/1/status", {
            "status": status, "expected_status": expected, **fields,
        }, client=client)

    def repair(self):
        with self.app.app_context():
            return dict(one("repairs", 1))

    def test_status_choices_follow_the_new_repair_workflow(self):
        self.assertEqual(STATUSES, (
            "À diagnostiquer", "En réparation", "En attente de pièces",
            "Réparation terminée", "Prêt", "Remis", "Annulé",
        ))
        for path in ("/repairs", "/repairs/1"):
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                self.assertNotIn('value="En attente d’accord"', html)
                position = [html.index('value="' + status + '"') for status in STATUSES]
                self.assertEqual(position, sorted(position))

    def test_removed_approval_status_is_rejected_by_the_server(self):
        self.assertEqual(self.change("En attente d’accord", "À diagnostiquer").status_code, 302)
        self.assertEqual(self.repair()["status"], "À diagnostiquer")
        self.assertIn("Statut invalide.", self.client.get("/").get_data(as_text=True))

    def test_waiting_for_parts_is_saved_and_coloured_in_list_detail_and_qr_summary(self):
        self.assertEqual(self.change("En réparation", "À diagnostiquer").status_code, 302)
        self.assertEqual(self.change("En attente de pièces", "En réparation").status_code, 302)
        self.assertEqual(self.repair()["status"], "En attente de pièces")
        for path in ("/repairs", "/repairs/1"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn('data-status="parts"', html)
            self.assertIn('value="En attente de pièces" selected', html)
        response = self.client.get("/repairs/1/summary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "En attente de pièces")
        with self.app.app_context():
            event = get_db().execute("SELECT description FROM events ORDER BY id DESC").fetchone()[0]
            self.assertIn("En réparation → En attente de pièces", event)

    def test_parts_status_keeps_ready_price_and_handover_requirements(self):
        self.change("En attente de pièces", "À diagnostiquer")
        self.assertEqual(self.change("Prêt", "En attente de pièces").status_code, 422)
        self.assertEqual(self.repair()["status"], "En attente de pièces")
        self.assertEqual(self.change("Réparation terminée", "En attente de pièces").status_code, 302)
        self.assertEqual(self.change("Prêt", "Réparation terminée", final_price="99.95").status_code, 302)
        self.assertEqual(self.repair()["final_price"], 9995)
        self.assertEqual(self.change("Remis", "Prêt").status_code, 422)
        self.assertEqual(self.repair()["status"], "Prêt")

    def test_technician_can_change_parts_status_and_stale_changes_are_rejected(self):
        self.assertEqual(self.post("/accounts", {
            "name": "Test Technician", "username": "tech", "email": "tech@example.test",
            "role": "technician", "password": "technician-test-passphrase",
        }).status_code, 302)
        tech = self.app.test_client()
        tech.get("/account/login")
        self.assertEqual(self.post("/account/login", {
            "identifier": "tech", "password": "technician-test-passphrase",
        }, client=tech).status_code, 302)
        self.assertIn('value="En attente de pièces"', tech.get("/repairs/1").get_data(as_text=True))
        self.assertEqual(self.change("En attente de pièces", "À diagnostiquer", client=tech).status_code, 302)
        self.assertEqual(self.change("En réparation", "À diagnostiquer").status_code, 302)
        self.assertEqual(self.repair()["status"], "En attente de pièces")
        self.assertIn("Ce statut a changé. Rechargez la page.", self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.change("En réparation", "En attente de pièces", client=tech).status_code, 302)

    def test_diagnostic_does_not_silently_clear_waiting_for_parts(self):
        self.change("En attente de pièces", "À diagnostiquer")
        self.assertEqual(self.post("/repairs/1/diagnosis", {"diagnosis": "Écran commandé."}).status_code, 302)
        repair = self.repair()
        self.assertEqual(repair["status"], "En attente de pièces")
        self.assertEqual(repair["diagnostic_state"], "completed")

    def test_parts_status_has_an_english_label(self):
        self.change("En attente de pièces", "À diagnostiquer")
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        html = self.client.get("/repairs/1").get_data(as_text=True)
        self.assertIn("Awaiting parts", html)
        self.assertNotIn("Awaiting approval", html)
