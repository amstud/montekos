import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from werkzeug.security import generate_password_hash

from montek import create_app
from montek.auth import PASSWORD_METHOD
from montek.db import get_db
from montek.services import create_repair, one


class FormParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.forms = []
        self.current = None
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "form":
            self.current = {**attributes, "inputs": []}
            self.forms.append(self.current)
        elif tag == "input" and self.current is not None:
            self.current["inputs"].append(attributes)
        elif tag == "a":
            self.links.append(attributes)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


class DeviceLocationV014Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "location-test",
                               "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
                               "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")})
        with self.app.app_context():
            db = get_db()
            self.ids = {}
            for role in ("admin", "technician"):
                self.ids[role] = db.execute("""INSERT INTO users(name,username,email,password_hash,role,active,created_at,updated_at)
                    VALUES(?,?,?,?,?,1,'2030-01-01','2030-01-01')""",
                    (role, role, f"{role}@example.test", generate_password_hash("testing1234", method=PASSWORD_METHOD), role)).lastrowid
            db.commit()
            self.repair_id = create_repair({"client": "Alex", "contact": "alex@example.test", "model": "iPhone 14",
                                            "problem": "Écran fissuré", "accessories": "", "location": "A1", "due": "2030-01-01"})
            self.other_id = create_repair({"client": "Sam", "contact": "", "model": "Cable", "problem": "Test", "accessories": "",
                                           "location": "B2", "due": "2030-01-01"})
        self.client = self.app.test_client()
        self.sign_in("admin")
        self.path = f"/repairs/{self.repair_id}/location"

    def tearDown(self):
        self.temp.cleanup()

    def sign_in(self, role):
        with self.client.session_transaction() as state:
            state.clear()
            state.update(user_id=self.ids[role], auth_version=1, csrf_token="location-csrf")

    def post(self, data=None, **kwargs):
        return self.client.post(self.path, data={"csrf_token": "location-csrf", "location": "Atelier",
                                                "expected_location": "A1", **(data or {})}, **kwargs)

    def repair(self):
        with self.app.app_context():
            return dict(one("repairs", self.repair_id))

    def movements(self):
        with self.app.app_context():
            return [row[0] for row in get_db().execute("""SELECT description FROM events WHERE repair_id=? AND description LIKE 'Déplacement%'
                                                      ORDER BY id""", (self.repair_id,))]

    def test_direct_location_changes_only_location_and_records_one_movement(self):
        before = self.repair()
        self.assertEqual(self.post({"status": "Remis", "due": "invalid", "diagnosis": "Injected", "final_price": "0"}).status_code, 302)
        self.assertEqual(self.repair(), {**before, "location": "Atelier"})
        self.assertEqual(self.movements(), ["Déplacement : A1 → Atelier"])

    def test_duplicate_save_does_not_record_a_false_movement(self):
        self.assertEqual(self.post({"location": "A1"}).status_code, 302)
        self.assertEqual(self.movements(), [])

    def test_other_information_edits_preserve_quick_location(self):
        self.post({"location": "Stock"})
        response = self.client.post(f"/repairs/{self.repair_id}/update", data={"csrf_token": "location-csrf",
            "status": "À diagnostiquer", "expected_status": "À diagnostiquer", "due": "2030-02-01", "model": "iPhone 14 Pro"})
        self.assertEqual(response.status_code, 302)
        repair = self.repair()
        self.assertEqual((repair["location"], repair["model"], repair["due"]), ("Stock", "iPhone 14 Pro", "2030-02-01"))
        self.assertEqual(self.movements(), ["Déplacement : A1 → Stock"])

    def test_stale_location_is_not_overwritten_and_refreshes_editor(self):
        self.post({"location": "Stock"})
        response = self.post({"location": "B3"})
        self.assertEqual(response.status_code, 409)
        html = response.get_data(as_text=True)
        self.assertIn("modifié entre-temps", html)
        form = next(form for form in FormParser(html).forms if form.get("action") == self.path)
        fields = {field["name"]: field.get("value") for field in form["inputs"]}
        self.assertEqual((fields["expected_location"], fields["location"]), ("Stock", "B3"))
        self.assertEqual(self.repair()["location"], "Stock")
        self.assertEqual(self.movements(), ["Déplacement : A1 → Stock"])

    def test_invalid_locations_are_recoverable_and_do_not_write(self):
        before = self.repair()
        for value in ("", " " * 5, "x" * 301, "Atelier\nStock", "A\x00B"):
            with self.subTest(value=value[:20]):
                response = self.post({"location": value})
                self.assertEqual(response.status_code, 422)
                self.assertIn('role="alert"', response.get_data(as_text=True))
                self.assertEqual(self.repair(), before)
        self.assertEqual(self.post({"expected_location": "x" * 301}).status_code, 422)
        self.assertEqual(self.movements(), [])

    def test_free_locations_are_preserved_and_safely_rendered(self):
        value = '<script>alert("A1")</script>'
        self.assertEqual(self.post({"location": value}).status_code, 302)
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertEqual(self.repair()["location"], value)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn(value, html)

    def test_closed_device_can_move_without_reopening_or_changing_price(self):
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE repairs SET status='Remis',final_price=14900,handed_over_at='2030-01-02T12:00:00' WHERE id=?", (self.repair_id,))
            db.commit()
        before = self.repair()
        self.assertEqual(self.post({"location": "Client"}).status_code, 302)
        self.assertEqual(self.repair(), {**before, "location": "Client"})

    def test_technician_can_move_device_and_disabled_account_cannot(self):
        self.sign_in("technician")
        self.assertEqual(self.post().status_code, 302)
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE users SET active=0 WHERE id=?", (self.ids["technician"],))
            db.commit()
        response = self.post({"location": "Stock", "expected_location": "Atelier"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/account/login", response.location)
        self.assertEqual(self.repair()["location"], "Atelier")

    def test_csrf_customer_mode_and_unknown_device_are_protected(self):
        self.assertEqual(self.post({"csrf_token": "wrong"}).status_code, 400)
        response = self.client.post("/repairs/99999/location", data={"csrf_token": "location-csrf", "location": "Atelier", "expected_location": "A1"})
        self.assertEqual(response.status_code, 404)
        with self.client.session_transaction() as state:
            state["customer_mode"] = True
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.repair()["location"], "A1")

    def test_header_editor_has_preset_existing_and_free_location_input(self):
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        parser = FormParser(html)
        form = next(form for form in parser.forms if form.get("action") == self.path)
        fields = {field["name"]: field for field in form["inputs"]}
        self.assertEqual(fields["csrf_token"]["value"], "location-csrf")
        self.assertEqual(fields["location"]["list"], "repair-locations")
        self.assertIn('<option value="Atelier">', html)
        self.assertIn('<option value="B2">', html)
        self.assertLess(html.index(self.path), html.index('class="detail-grid"'))

    def test_detail_subpages_return_to_semantic_parent(self):
        for path, target in ((f"/repairs/{self.repair_id}", "/repairs"), ("/repairs/new", "/repairs"),
                             (f"/repairs/{self.repair_id}/diagnosis", f"/repairs/{self.repair_id}"),
                             (f"/repairs/{self.repair_id}/signatures", f"/repairs/{self.repair_id}"),
                             (f"/repairs/{self.repair_id}/quote", f"/repairs/{self.repair_id}")):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                links = FormParser(response.get_data(as_text=True)).links
                self.assertTrue(any(link.get("href") == target and "back-link" in link.get("class", "").split() for link in links))


if __name__ == "__main__":
    unittest.main()
