"""Integration coverage for compatibility assets, independent of a Safari user agent."""
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from montek import create_app
from montek.db import get_db


class Assets(HTMLParser):
    def __init__(self,html):
        super().__init__()
        self.scripts=[]
        self.styles=[]
        self.feed(html)

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=="script" and attrs.get("src"):
            self.scripts.append(attrs)
        elif tag=="link" and attrs.get("rel")=="stylesheet":
            self.styles.append(attrs["href"])


class UICompatIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"compat-test-v023",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        with self.app.app_context():
            connection=get_db()
            client_id=connection.execute("INSERT INTO clients(name) VALUES('Compatibility fixture')").lastrowid
            connection.execute("INSERT INTO repairs(client_id,client,model,problem,due,created_at) VALUES(?,'Compatibility fixture','Tablet','Screen','2030-01-01','2026-10-14')",(client_id,))
            connection.commit()
        self.client=self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def page(self,path):
        response=self.client.get(path)
        self.assertEqual(response.status_code,200,path)
        return Assets(response.get_data(as_text=True))

    def compatibility_before_consumers(self,assets):
        names=[Path(urlsplit(item["src"]).path).name for item in assets.scripts]
        candidates=[]
        for name in ("dialog-compat.js","form-compat.js"):
            matches=[index for index,value in enumerate(names) if value==name]
            self.assertEqual(len(matches),1,"Each shared compatibility initializer must load once")
            candidates+=matches
            self.assertIn("defer",assets.scripts[matches[0]])
            self.assertIn("v=0.27",assets.scripts[matches[0]]["src"])
        compat=max(candidates)
        consumers={"app.js","navigation.js","calendar.js","qr-selector.js","sales.js","photos.js","daily.js","tasks.js"}
        for index,name in enumerate(names):
            if name in consumers:
                self.assertGreater(index,compat,name)
                self.assertIn("defer",assets.scripts[index],name)

    def test_staff_pages_initialize_compatibility_before_modal_and_form_consumers(self):
        for path in ("/","/prices/scan","/repairs/1","/repairs/1/diagnosis","/tasks","/daily","/stock"):
            with self.subTest(path=path):
                self.compatibility_before_consumers(self.page(path))

    def test_customer_photo_form_initializes_compatibility_before_photo_submit(self):
        self.client.get("/intakes")
        with self.client.session_transaction() as state:
            token=state["csrf_token"]
        result=self.client.post("/intake/start",data={"csrf_token":token,"kind":"intake"})
        self.assertEqual(result.status_code,302)
        self.compatibility_before_consumers(self.page("/intake"))

    def test_closed_dialog_rule_is_loaded_for_all_staff_pages(self):
        for path in ("/","/prices/scan","/repairs/1","/tasks"):
            with self.subTest(path=path):
                assets=self.page(path)
                sources=[]
                for url in assets.styles:
                    source=Path(self.app.static_folder)/urlsplit(url).path.removeprefix("/static/")
                    sources.append(source.read_text(encoding="utf-8"))
                css="\n".join(sources)
                self.assertRegex(css,r"dialog\s*:not\(\s*\[open\]\s*\)\s*\{[^}]*display\s*:\s*none\s*!important",path)


if __name__=="__main__":
    unittest.main()
