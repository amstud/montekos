import io
import json
import unittest
from pathlib import Path
from PIL import Image

import test_app
from montek.db import get_db


class PhotoPreviewTests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()
        raw = io.BytesIO()
        with Image.new("RGB", (1600, 1200), "blue") as image:
            image.save(raw, "JPEG")
        self.raw = raw.getvalue()
        with self.case.app.app_context():
            self.name = "a" * 32 + ".jpg"
            self.path = Path(self.case.app.config["UPLOAD_FOLDER"]) / self.name
            self.path.write_bytes(self.raw)
            db = get_db()
            db.execute("UPDATE repairs SET photo=? WHERE id=1", (self.name,))
            db.commit()

    def tearDown(self):
        self.case.tearDown()

    def image_size(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        try:
            with Image.open(io.BytesIO(response.data)) as image:
                return image.size
        finally:
            response.close()

    def test_legacy_photo_preview_is_small_and_original_is_unchanged(self):
        files = set(self.path.parent.iterdir())
        response = self.case.client.get("/photos/" + self.name + "?preview=1")
        self.assertEqual(self.image_size(response), (640, 480))
        original = self.case.client.get("/photos/" + self.name)
        self.assertEqual(self.image_size(original), (1600, 1200))
        original.close()
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(set(self.path.parent.iterdir()), files)
        self.assertEqual(self.case.client.get("/photos/not-a-generated-name.jpg?preview=1").status_code, 404)

    def test_customer_preview_remains_scoped_to_own_intake(self):
        self.case.start_customer()
        signature = json.dumps([[[.1, .2], [.2, .4], [.5, .3]]])
        response=self.case.post("/intake", {**self.case.customer_data("staff"),
                                  "first_name": "Sam", "last_name": "Exemple", "phone": "5145550123",
                                  "email": "sam@example.test", "completion": "staff",
                                  "acceptance_signature": signature,
                                  "photo": (io.BytesIO(self.raw), "camera.jpg")})
        self.assertEqual(response.status_code,302)
        self.assertLessEqual(max(self.image_size(self.case.client.get("/intake/photo?preview=1"))), 640)
        denied = self.case.client.get("/photos/" + self.name + "?preview=1")
        self.assertEqual(denied.status_code, 302)
        self.assertIn("/intake/receipt", denied.headers["Location"])

    def test_diagnostic_and_catalogue_previews_keep_dossier_and_session_guards(self):
        for path, data in (("/repairs/1/diagnosis", {"diagnosis": "Tests", "photos": (io.BytesIO(self.raw), "camera.jpg")}),
                           ("/prices/catalog", {"name": "Chargeur", "price": "15", "photos": (io.BytesIO(self.raw), "reference.jpg")})):
            self.assertEqual(self.case.post(path, data).status_code, 302)
        diagnostic = "/repairs/1/diagnosis/photos/1?preview=1"
        catalogue = "/prices/photos/1?preview=1"
        for path in (diagnostic, catalogue):
            self.assertLessEqual(max(self.image_size(self.case.client.get(path))), 640)
        self.case.post("/repairs/new", {"client": "Test", "model": "Tablette", "problem": "Charge", "location": "A1", "due": "2030-01-01"})
        self.assertEqual(self.case.client.get("/repairs/2/diagnosis/photos/1?preview=1").status_code, 404)
        self.assertEqual(self.case.client.get("/prices/photos/999?preview=1").status_code, 404)
        self.case.start_customer()
        for path in (diagnostic, catalogue):
            self.assertEqual(self.case.client.get(path).status_code, 302)


if __name__ == "__main__":
    unittest.main()
