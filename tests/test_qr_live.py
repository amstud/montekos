import unittest
from html.parser import HTMLParser

import test_app
from montek.services import one


class ScannerMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.inputs = []
        self.links = []
        self.forms = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and "src" in values:
            self.scripts.append(values["src"])
        if tag == "input":
            self.inputs.append(values)
        if tag == "a":
            self.links.append(values)
        if tag == "form":
            self.forms.append(values)


class LiveQRIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_qr_page_loads_reader_before_controllers_without_native_shutter(self):
        response = self.case.client.get("/qr")
        self.assertEqual(response.status_code, 200)
        markup = ScannerMarkup()
        markup.feed(response.get_data(as_text=True))
        reader = next(index for index, src in enumerate(markup.scripts) if "/qr-camera.js" in src)
        app = next(index for index, src in enumerate(markup.scripts) if "/app.js" in src)
        picker = next(index for index, src in enumerate(markup.scripts) if "/qr-selector.js" in src)
        self.assertLess(reader, app)
        self.assertLess(reader, picker)
        self.assertFalse(any("capture" in field for field in markup.inputs))
        self.assertTrue(any(link.get("href") == "/camera/setup" for link in markup.links))
        self.assertTrue(any(form.get("action") == "/qr/resolve" and form.get("method") == "post"
                            for form in markup.forms))
        self.assertTrue(any(field.get("name") == "csrf_token" and field.get("value") == self.case.csrf
                            for field in markup.inputs))

    def test_automatic_resolution_keeps_csrf_and_customer_mode_boundaries(self):
        response = self.case.client.post("/qr/resolve", data={"payload": "MONTEK:DEVICE:1"})
        self.assertEqual(response.status_code, 400)
        response = self.case.post("/qr/resolve", {"payload": "MONTEK:DEVICE:1"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/repairs/1"))
        self.case.start_customer()
        self.assertEqual(self.case.client.get("/qr").status_code, 302)
        response = self.case.post("/qr/resolve", {"payload": "MONTEK:LOCATION:OTHER", "repair_id": "1"})
        self.assertEqual(response.status_code, 302)
        with self.case.app.app_context():
            self.assertEqual(one("repairs", 1)["location"], "A1")


if __name__ == "__main__":
    unittest.main()
