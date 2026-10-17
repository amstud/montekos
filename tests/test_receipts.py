import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from montek import create_app
from montek.db import get_db
from montek.services import one


SIGNATURE = json.dumps([[[.1, .4], [.2, .3], [.3, .5], [.5, .2]]])


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "receipt-test",
                               "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
                               "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")})
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]
        self.assertEqual(self.post("/repairs/new", {"client": "Other customer", "contact": "other@example.com",
                                  "model": "Other device", "problem": "Other problem",
                                  "location": "A1", "due": "2030-01-01"}).status_code,302)

    def tearDown(self):
        self.temp.cleanup()

    def post(self, url, data=None):
        fields={**(data or {}), "csrf_token": self.csrf}
        if url=="/repairs/new" and "photo" not in fields:
            fields["photo"]=self.photo()
        response = self.client.post(url, data=fields)
        response.request.environ["wsgi.input"].close()
        return response

    def photo(self):
        image = io.BytesIO()
        with Image.new("RGB", (24, 18), "blue") as picture:
            picture.save(image, format="PNG")
        image.seek(0)
        return image, "camera.png"

    def intake(self, completion="customer", photo=True):
        self.client.get("/intakes")
        self.post("/intake/start", {"kind": "intake"})
        fields = {"last_name": "Martin", "first_name": "Lou", "phone": "5145550123",
                  "email": "lou@example.com", "address": "10 rue Exemple, Montréal",
                  "completion": completion, "device_type": "tablet", "brand": "Samsung",
                  "model": "Galaxy Tab", "serial": "SER-42", "problem": "Écran cassé\nNe démarre plus",
                  "accessories": "Chargeur et étui", "acceptance_signature": SIGNATURE,
                  "diagnostic_consent":"1", **{"policy_"+str(index):"1" for index in range(1,5)}}
        if photo:
            fields["photo"] = self.photo()
        self.assertEqual(self.post("/intake", fields).status_code, 302)
        fields.pop("photo",None)
        return fields

    def staff_session(self):
        with self.client.session_transaction() as session:
            session.pop("customer_mode", None)
            session.pop("customer_receipt_intake", None)

    def test_customer_receipt_contains_details_qr_signature_and_no_photo(self):
        self.intake(photo=True)
        self.assertIn(b"/intake/print", self.client.get("/intake/receipt").data)
        response = self.client.get("/intake/print")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        html = response.get_data(as_text=True)
        for value in ("Martin", "Lou", "5145550123", "lou@example.com", "10 rue Exemple, Montréal",
                      "Samsung", "Galaxy Tab", "SER-42", "Écran cassé", "Ne démarre plus",
                      "Chargeur et étui", "MONTEK:DEVICE:2", "Signature d’acceptation",
                      'class="receipt-signature-drawing"', 'class="receipt-qr-code"'):
            self.assertIn(value, html)
        self.assertIn('<path d="M100.00,120.00', html)
        self.assertNotIn("<img", html)
        self.assertNotIn("/intake/photo", html)
        self.assertNotIn("camera.png", html)
        self.assertNotIn("Conservez ce reçu", html)
        self.assertNotIn("Keep this receipt", html)
        with self.app.app_context():
            photo = one("repairs", 2)["photo"]
            self.assertTrue(photo)
            self.assertNotIn(photo, html)
            entered = self.app.jinja_env.filters["date_time"](one("repairs", 2)["intake_at"])
            self.assertIn(entered, html)

    def test_customer_receipt_ignores_foreign_identifiers_and_blocks_staff_receipts(self):
        self.intake()
        html = self.client.get("/intake/print?repair_id=1&intake_id=99").get_data(as_text=True)
        self.assertIn("MONTEK:DEVICE:2", html)
        self.assertNotIn("Other customer", html)
        self.assertNotIn("Other device", html)
        response = self.client.get("/repairs/1/receipt")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/intake/receipt")
        self.staff_session()
        self.assertEqual(self.client.get("/intake/print").status_code, 403)

    def test_partial_intake_and_staff_completion_preserve_acceptance(self):
        fields = self.intake(completion="staff")
        html = self.client.get("/intake/print").get_data(as_text=True)
        self.assertIn("Lou", html)
        self.assertIn('class="receipt-signature-drawing"', html)
        self.assertNotIn('class="receipt-qr-code"', html)
        self.assertIn("Galaxy Tab", html)
        with self.app.app_context():
            original = dict(one("intakes", 1))
        self.staff_session()
        result = self.post("/intakes/1/complete", {**fields, "location": "Réception",
                                                  "due": "2030-05-01"})
        self.assertEqual(result.status_code, 302)
        html = self.client.get("/repairs/2/receipt").get_data(as_text=True)
        self.assertIn("Galaxy Tab", html)
        self.assertIn("MONTEK:DEVICE:2", html)
        self.assertIn("2030-05-01", html)
        self.assertIn('class="receipt-signature-drawing"', html)
        with self.app.app_context():
            repair = one("repairs", 2)
            self.assertEqual(repair["intake_at"], original["received_at"])
            self.assertEqual(repair["acceptance_signature"], original["acceptance_signature"])
            self.assertEqual(repair["acceptance_signed_at"], original["acceptance_signed_at"])

    def test_staff_receipt_supports_legacy_contact_and_escaped_text(self):
        html = self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertIn("Other customer", html)
        self.assertIn("other@example.com", html)
        self.assertIn("MONTEK:DEVICE:1", html)
        self.assertIn("Signature à recueillir", html)
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET model=? WHERE id=1", ('<script>alert("test")</script>',))
            get_db().commit()
        html = self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertIn("&lt;script&gt;alert", html)
        self.assertNotIn('<script>alert("test")', html)

    def test_paper_formats_and_missing_customer_receipt(self):
        for paper in ("56", "58", "80"):
            response = self.client.get(f"/repairs/1/receipt?paper={paper}")
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn(f'data-paper="{paper}"', html)
            self.assertIn(f'<option value="{paper}" selected>', html)
            self.assertIn("css/receipt.css?v=0.28", html)
            self.assertIn("js/receipt.js?v=0.28", html)
            self.assertLess(html.index("data-receipt-print"), html.index('<main class="thermal-receipt"'))
        self.assertEqual(self.client.get("/repairs/1/receipt?paper=../etc").status_code, 400)
        self.assertEqual(self.client.get("/repairs/99/receipt").status_code, 404)
        with self.client.session_transaction() as session:
            session["customer_mode"] = True
        response = self.client.get("/intake/print")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/intake")
        with self.client.session_transaction() as session:
            session["customer_receipt_intake"] = 99
        self.assertEqual(self.client.get("/intake/print").status_code, 404)

    def test_customer_small_roll_keeps_receipt_details_and_selected_format(self):
        self.intake()
        html = self.client.get("/intake/print?paper=56").get_data(as_text=True)
        self.assertIn('data-paper="56"', html)
        self.assertIn('<option value="56" selected>', html)
        self.assertIn("MONTEK:DEVICE:2", html)
        self.assertIn('class="receipt-signature-drawing"', html)
        self.assertIn("Galaxy Tab", html)
        self.assertEqual(self.client.get("/intake/print?paper=54").status_code, 400)

    def test_customer_can_return_from_either_receipt_only_with_workshop_code(self):
        self.intake()
        saved = self.client.get("/intake/receipt").get_data(as_text=True)
        self.assertLess(saved.index('class="receipt-workshop-actions"'), saved.index("Votre fiche est enregistrée"))
        self.assertIn('href="/intake/exit"', saved)
        printed = self.client.get("/intake/print").get_data(as_text=True)
        self.assertIn('class="receipt-workshop-return" href="/intake/exit"', printed)
        self.assertIn('href="/intake/receipt">← Retour au reçu</a>', printed)
        self.assertLess(printed.index('class="receipt-workshop-return"'), printed.index('<main class="thermal-receipt"'))
        self.assertEqual(self.client.get("/intake/exit").status_code, 200)
        denied = self.post("/intake/exit", {"return_code": "0000"})
        self.assertEqual(denied.status_code, 422)
        with self.client.session_transaction() as session:
            self.assertTrue(session["customer_mode"])
            self.assertEqual(session["customer_receipt_intake"], 1)
        self.assertEqual(self.client.get("/repairs/1").headers["Location"], "/intake/receipt")
        accepted = self.post("/intake/exit", {"return_code": "9030"})
        self.assertEqual(accepted.status_code, 302)
        self.assertEqual(accepted.headers["Location"], "/intakes")
        with self.client.session_transaction() as session:
            self.assertNotIn("customer_mode", session)
            self.assertNotIn("customer_receipt_intake", session)
        self.assertEqual(self.client.get("/intake/print").status_code, 403)
        staff = self.client.get("/repairs/2/receipt").get_data(as_text=True)
        self.assertNotIn('class="receipt-workshop-return"', staff)
        self.assertIn('href="/repairs/2">← Retour</a>', staff)

    def test_return_receipt_prints_both_signatures_and_the_exit_date(self):
        self.intake()
        self.staff_session()
        exit_signature = json.dumps([[[.65, .2], [.8, .7], [.9, .4]]])
        self.post("/repairs/2/status", {"status": "Prêt", "expected_status": "À diagnostiquer", "final_price": "49.99"})
        self.post("/repairs/2/signatures", {"kind": "exit", "signature": exit_signature})
        self.assertEqual(self.post("/repairs/2/status", {"status": "Remis", "expected_status": "Prêt"}).status_code, 302)
        for paper in ("56", "58", "80"):
            html = self.client.get(f"/repairs/2/receipt?paper={paper}").get_data(as_text=True)
            self.assertIn("Signature d’acceptation", html)
            self.assertIn("Signature de sortie", html)
            self.assertIn('id="receipt-exit-signature-title"', html)
            self.assertIn('<path d="M100.00,120.00', html)
            self.assertIn('<path d="M650.00,60.00', html)
            self.assertEqual(html.count('class="receipt-signature-drawing"'), 6)
            self.assertNotIn("Remise confirmée sans signature", html)
            with self.app.app_context():
                signed_at = self.app.jinja_env.filters["date_time"](one("repairs", 2)["exit_signed_at"])
            self.assertIn(signed_at, html)
            self.assertNotIn("<img", html)

    def test_exit_section_waits_for_handover_and_override_never_fabricates_signature(self):
        self.post("/repairs/1/signatures", {"kind": "exit", "signature": SIGNATURE})
        before = self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertNotIn('id="receipt-exit-signature-title"', before)
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET exit_signature='',exit_signed_at='' WHERE id=1")
            get_db().commit()
        self.post("/repairs/1/status", {"status": "Remis", "expected_status": "À diagnostiquer", "final_price": "0", "confirm_handover": "yes"})
        html = self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertIn('id="receipt-exit-signature-title"', html)
        self.assertIn("Remise confirmée sans signature", html)
        self.assertNotIn('class="receipt-signature-drawing"', html)

    def test_customer_return_receipt_remains_bound_to_its_own_intake(self):
        self.intake()
        self.staff_session()
        self.post("/repairs/1/status", {"status": "Prêt", "expected_status": "À diagnostiquer", "final_price": "0"})
        self.post("/repairs/1/signatures", {"kind": "exit", "signature": SIGNATURE})
        self.post("/repairs/1/status", {"status": "Remis", "expected_status": "Prêt"})
        with self.client.session_transaction() as session:
            session["customer_mode"] = True
            session["customer_receipt_intake"] = 1
        html = self.client.get("/intake/print?repair_id=1").get_data(as_text=True)
        self.assertIn("MONTEK:DEVICE:2", html)
        self.assertNotIn('id="receipt-exit-signature-title"', html)
        self.assertNotIn("Other customer", html)


if __name__ == "__main__":
    unittest.main()
