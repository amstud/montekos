import io
import json
import tempfile
import unittest
from pathlib import Path
from flask import template_rendered
from PIL import Image
from montek import create_app
from montek.backup import export_data,restore_data
from montek.db import get_db
from montek.services import one,diagnosis_report

SIGNATURE=json.dumps([[[0.1,0.4],[0.2,0.3],[0.3,0.5],[0.5,0.2]]])


class WorkflowV07Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"workflow-test",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
        self.post("/repairs/new",{"client":"Alex","model":"Dell XPS","problem":"Ne charge pas",
            "location":"A1","due":"2030-01-01"})
        self.initial_photos=set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())

    def tearDown(self):
        self.temp.cleanup()

    def post(self,url,data=None):
        data=dict(data or {})
        if url=="/repairs/new" and "photo" not in data:
            data["photo"]=self.photo("orange")
        response=self.client.post(url,data={**(data or {}),"csrf_token":self.csrf})
        response.request.environ["wsgi.input"].close()
        return response

    def photo(self,color="blue"):
        stream=io.BytesIO()
        Image.new("RGBA",(64,48),color).save(stream,format="PNG")
        stream.seek(0)
        return stream,"camera.png"

    def status(self,value,expected,**fields):
        return self.post("/repairs/1/status",{"status":value,"expected_status":expected,**fields})

    def item(self):
        return self.post("/repairs/1/items",{"label":"Batterie","part":"80","hours":"0","rate":"75"})

    def test_direct_status_without_quote_or_approval_keeps_price_and_handover_requirements(self):
        self.status("En attente de pièces","À diagnostiquer")
        for path in ('/repairs', '/repairs/1'):
            html = self.client.get(path).get_data(as_text=True)
            self.assertNotRegex(html, r'<option[^>]*value="(?:En réparation|Prêt|Remis)"[^>]*disabled')
        self.assertEqual(self.status("En réparation","En attente de pièces").status_code,302)
        self.assertEqual(self.status("Prêt","En réparation").status_code,422)
        self.assertEqual(self.status("Prêt","En réparation",final_price="100").status_code,302)
        self.assertEqual(self.status("Remis","Prêt").status_code,422)
        self.assertEqual(self.status("Remis","Prêt",exit_signature=SIGNATURE).status_code,302)
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual((repair["status"],repair["approved"],repair["final_price"]),("Remis",0,10000))
            self.assertEqual(get_db().execute("SELECT count(*) FROM quote_items").fetchone()[0],0)
            self.assertTrue(repair["handed_over_at"])

    def test_direct_device_update_without_approval_and_stale_status_rejected(self):
        self.post("/repairs/1/update",{"status":"En réparation","expected_status":"À diagnostiquer",
            "location":"B2","due":"2030-02-01"})
        self.status("En attente de pièces","À diagnostiquer")
        with self.app.app_context():
            self.assertEqual((one("repairs",1)["status"],one("repairs",1)["location"]),("En réparation","B2"))
        self.assertEqual(self.status("Remis","En réparation",final_price="0",confirm_handover="yes").status_code,302)
        with self.app.app_context():
            self.assertTrue(one("repairs",1)["handover_override"])

    def test_optional_quote_does_not_force_agreement_and_ready_cost_edit_revokes_stale_price(self):
        self.item()
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"À diagnostiquer")
        self.status("En réparation","À diagnostiquer")
        self.item()
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"En réparation")
        self.status("Prêt","En réparation",final_price="200",exit_signature=SIGNATURE)
        self.post("/repairs/1/approve")
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"Prêt")
        self.post("/repairs/1/items/1/remove")
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["status"],"En réparation")
            self.assertIsNone(repair["final_price"])
            self.assertEqual(repair["exit_signature"],"")

    def test_one_report_retains_all_legacy_diagnosis_content(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Batterie usée","diagnosis_tests":"Chargeur testé",
            "diagnosis_action":"Remplacer batterie"})
        with self.app.app_context():
            report=diagnosis_report(one("repairs",1))
        self.assertEqual(report,"Chargeur testé\n\nBatterie usée\n\nRemplacer batterie")
        html = self.client.get('/repairs/1/diagnosis').get_data(as_text=True)
        self.assertEqual(html.count('<textarea'), 1)
        self.assertIn('name="photos"', html)
        self.assertIn(' multiple ', html)
        self.assertIn('Chargeur testé', html)
        self.assertIn('Remplacer batterie', html)
        self.post("/repairs/1/diagnosis",{"diagnosis":report+"\nTest final OK"})
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertIn("Chargeur testé",repair["diagnosis"])
            self.assertIn("Remplacer batterie",repair["diagnosis"])
            self.assertEqual((repair["diagnosis_tests"],repair["diagnosis_action"]),("",""))

    def test_diagnostic_photos_are_separate_sanitized_and_scoped_to_repair(self):
        self.post("/repairs/1/photo",{"photo":self.photo("green")})
        with self.app.app_context():
            intake_photo=one("repairs",1)["photo"]
        response=self.post("/repairs/1/diagnosis",{"diagnosis":"Connecteur endommagé",
            "photos":[self.photo("red"),self.photo("blue")]})
        self.assertEqual(response.status_code,302)
        with self.app.app_context():
            rows=get_db().execute("SELECT * FROM repair_photos ORDER BY id").fetchall()
            self.assertEqual(len(rows),2)
            self.assertEqual(one("repairs",1)["photo"],intake_photo)
        response=self.client.get("/repairs/1/diagnosis/photos/1")
        self.assertEqual(response.headers["Cache-Control"],"private, no-store")
        with Image.open(io.BytesIO(response.data)) as image:
            self.assertEqual((image.format,image.mode),("JPEG","RGB"))
        response.close()
        self.post("/repairs/new",{"client":"Sam","model":"iPad","problem":"Écran","due":"2030-01-01"})
        self.assertEqual(self.client.get("/repairs/2/diagnosis/photos/1").status_code,404)
        with self.client.session_transaction() as session:
            session["customer_mode"]=True
        self.assertEqual(self.client.get("/repairs/1/diagnosis/photos/1").status_code,302)

    def test_invalid_diagnostic_photo_is_atomic_and_keeps_report_input(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Ancien diagnostic"})
        response=self.post("/repairs/1/diagnosis",{"diagnosis":"Nouveau diagnostic",
            "photos":[self.photo(),(io.BytesIO(b"not a photo"),"bad.jpg")]})
        self.assertEqual(response.status_code,422)
        self.assertIn('Nouveau diagnostic', response.get_data(as_text=True))
        self.assertIn('role="alert"', response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnosis"],"Ancien diagnostic")
            self.assertEqual(get_db().execute("SELECT count(*) FROM repair_photos").fetchone()[0],0)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),self.initial_photos)

    def test_diagnostic_photo_limit_and_closed_record_protection(self):
        response=self.post("/repairs/1/diagnosis",{"diagnosis":"Tests","photos":[self.photo() for _ in range(5)]})
        self.assertEqual(response.status_code,422)
        self.status("Remis","À diagnostiquer",final_price="10",confirm_handover="yes")
        self.post("/repairs/1/diagnosis",{"diagnosis":"Impossible","photos":self.photo()})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnosis"],"")
            self.assertEqual(get_db().execute("SELECT count(*) FROM repair_photos").fetchone()[0],0)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),self.initial_photos)

    def test_diagnostic_photos_backup_roundtrip_and_legacy_backup_compatibility(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Tests","photos":[self.photo(),self.photo("red")]})
        with self.app.app_context():
            payload=export_data()
            names={row["photo"] for row in payload["tables"]["repair_photos"]}
            self.assertEqual(set(payload["photos"]),names|{payload["tables"]["repairs"][0]["photo"]})
            restore_data(payload)
            rows=get_db().execute("SELECT * FROM repair_photos").fetchall()
            self.assertEqual(len(rows),2)
            self.assertTrue(all(row["photo"] not in names for row in rows))
            self.assertTrue(all((Path(self.app.config["UPLOAD_FOLDER"])/row["photo"]).is_file() for row in rows))
            legacy=export_data()
            legacy["tables"].pop("repair_photos")
            legacy["photos"]={name:data for name,data in legacy["photos"].items() if name==legacy["tables"]["repairs"][0]["photo"]}
            restore_data(legacy)
            self.assertEqual(get_db().execute("SELECT count(*) FROM repair_photos").fetchone()[0],0)
            self.assertEqual(one("repairs",1)["diagnosis"],"Tests")

    def test_missing_or_invalid_diagnostic_photo_backup_preserves_existing_records(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Tests","photos":self.photo()})
        with self.app.app_context():
            payload=export_data()
            current_name=payload["tables"]["repair_photos"][0]["photo"]
            payload["photos"]={}
            with self.assertRaises(ValueError):
                restore_data(payload)
            self.assertEqual(get_db().execute("SELECT photo FROM repair_photos").fetchone()[0],current_name)
            payload=export_data()
            payload["tables"]["repair_photos"][0]["repair_id"]=999
            existing=set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())
            with self.assertRaises(ValueError):
                restore_data(payload)
            self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),existing)
            self.assertEqual(get_db().execute("SELECT repair_id FROM repair_photos").fetchone()[0],1)

    def test_calendar_due_filter_excludes_closed_devices(self):
        self.post("/repairs/new",{"client":"Sam","model":"iPad","problem":"Écran","due":"2030-01-02"})
        self.post("/repairs/new",{"client":"Nora","model":"Phone","problem":"Écran","due":"2030-01-01"})
        self.post("/repairs/3/status",{"status":"Remis","expected_status":"À diagnostiquer",
            "final_price":"20","confirm_handover":"yes"})
        contexts=[]
        def capture(sender,template,context,**extra):
            contexts.append(context)
        template_rendered.connect(capture,self.app)
        try:
            response=self.client.get("/repairs?due=2030-01-01")
        finally:
            template_rendered.disconnect(capture,self.app)
        self.assertEqual(response.status_code,200)
        self.assertEqual([row["id"] for row in contexts[-1]["active_repairs"]],[1])
        self.assertEqual(contexts[-1]["handed_over_repairs"],[])
        self.assertEqual(contexts[-1]["due_filter"],"2030-01-01")
        self.assertEqual(self.client.get("/repairs?due=not-a-date").status_code,302)


if __name__=="__main__":
    unittest.main()
