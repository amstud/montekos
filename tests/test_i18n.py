from tests.photo_fixtures import device_photo
import tempfile
import unittest
from pathlib import Path

from montek import create_app
from montek.db import get_db, settings


class InterfaceLanguageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"i18n-test",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
        self.post("/repairs/new",{"client":"Appareils","contact":"test@example.com",
            "model":"Prêt","problem":"Ne charge pas","location":"A1","due":"2030-01-01"})

    def tearDown(self):
        self.temp.cleanup()

    def post(self,url,data):
        data=dict(data)
        if url=="/repairs/new" and "photo" not in data:
            data["photo"]=device_photo()
        return self.client.post(url,data={**data,"csrf_token":self.csrf})

    def set_language(self,interface="en",messages="fr"):
        return self.post("/settings",{"shop":"Montek","hourly_rate":"75","tps":"5",
            "tvq":"9.975","language":messages,"ui_language":interface})

    def test_french_default_and_independent_message_language(self):
        page=self.client.get("/").get_data(as_text=True)
        self.assertIn('lang="fr"',page)
        self.assertIn("Aujourd’hui",page)
        self.set_language(interface="en",messages="fr")
        with self.app.app_context():
            self.assertEqual(settings()["ui_language"],"en")
            self.assertEqual(settings()["language"],"fr")
            repair=get_db().execute("SELECT tax_tps,tax_tvq FROM repairs WHERE id=1").fetchone()
            self.assertEqual(tuple(repair),("5","9.975"))
        page=self.client.get("/settings").get_data(as_text=True)
        self.assertIn("Settings saved. Tax rates on existing repairs are preserved.",page)
        self.assertIn("Interface language",page)
        self.assertIn("Default message language",page)

    def test_major_pages_render_in_english(self):
        self.set_language()
        pages={"/":"Today","/repairs":"Devices","/repairs/new":"Receive a device",
            "/clients":"Customers","/tasks":"Tasks","/stock":"Stock &amp; orders",
            "/tools":"Tools","/reports":"Reports","/settings":"Interface language",
            "/diagnostics":"Diagnostics",
            "/repairs/1/diagnosis":"Technical diagnosis",
            "/qr":"Scan a device","/intakes":"Customer intake",
            "/repairs/1/signatures":"Customer signatures"}
        for url,label in pages.items():
            with self.subTest(url=url):
                response=self.client.get(url)
                self.assertEqual(response.status_code,200)
                page=response.get_data(as_text=True)
                self.assertIn('lang="en"',page)
                self.assertIn(label,page)

    def test_translated_labels_keep_internal_enum_values_and_user_data(self):
        self.set_language()
        page=self.client.get("/repairs").get_data(as_text=True)
        self.assertIn('value="À diagnostiquer"',page)
        self.assertIn(">Awaiting diagnosis</option>",page)
        detail=self.client.get("/repairs/1").get_data(as_text=True)
        self.assertIn("<title>Prêt · Montek OS</title>",detail)
        self.assertIn('name="model"',detail)
        self.assertIn('value="Prêt"',detail)
        self.assertIn("Appareils",detail)
        self.assertIn("Ne charge pas",detail)

    def test_price_and_unsigned_pickup_requirements_translate(self):
        self.set_language()
        self.post("/repairs/1/items",{"label":"Batterie","part":"80","shipping":"0",
            "hours":"0","rate":"75","other":"0","credit":"0"})
        self.post("/repairs/1/approve",{})
        response=self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation"})
        self.assertEqual(response.status_code,422)
        self.assertIn("Final price required",response.get_data(as_text=True))
        self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation","final_price":"92"})
        page=self.client.get("/repairs").get_data(as_text=True)
        self.assertIn(">Ready</option>",page)
        self.assertIn("$92.00 CAD",page)
        response=self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt"})
        self.assertEqual(response.status_code,422)
        self.assertIn("Pickup signature",response.get_data(as_text=True))
        self.assertIn("I confirm handing over the device without a pickup signature.",response.get_data(as_text=True))

    def test_customer_form_uses_selected_interface_language(self):
        self.set_language()
        self.client.get("/intakes")
        self.post("/intake/start",{"kind":"intake"})
        page=self.client.get("/intake").get_data(as_text=True)
        self.assertIn('lang="en"',page)
        self.assertIn("Your contact details",page)
        self.assertIn("First name",page)
        self.assertIn("Acceptance signature",page)
        self.assertNotIn('class="side-nav"',page)

    def test_invalid_language_does_not_replace_settings(self):
        self.set_language()
        self.set_language(interface="es")
        with self.app.app_context():
            self.assertEqual(settings()["ui_language"],"en")
        page=self.client.get("/settings").get_data(as_text=True)
        self.assertIn("Invalid language.",page)


if __name__=="__main__":
    unittest.main()
