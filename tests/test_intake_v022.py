import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from montek import create_app
from montek.db import get_db
from montek.intake import new_self_completed_count
from montek.intake_policy import INTAKE_LEGACY_DEFAULTS, POLICY_VERSION, init_intake_schema, validate_intake_policy

SIGNATURE=json.dumps([[[.1,.4],[.2,.3],[.3,.5],[.5,.2]]])


class IntakeV022Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"intake-v022",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),"UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/intakes")
        with self.client.session_transaction() as saved:
            self.csrf=saved["csrf_token"]
        self.post("/intake/start",{"kind":"intake"})

    def tearDown(self):
        self.temp.cleanup()

    def post(self,url,data):
        response=self.client.post(url,data={**data,"csrf_token":self.csrf})
        response.request.environ["wsgi.input"].close()
        return response

    def photo(self):
        stream=io.BytesIO()
        with Image.new("RGB",(40,30),"orange") as image:
            image.save(stream,"PNG")
        stream.seek(0)
        return stream,"device.png"

    def fields(self,completion="customer",photo=True):
        fields={"first_name":"Sam","last_name":"Test","phone":"5145550100","email":"",
            "completion":completion,"device_type":"phone","brand":"Motorola","model":"G Play",
            "problem":"Écran cassé","acceptance_signature":SIGNATURE,"diagnostic_consent":"1",
            **{"policy_"+str(index):"1" for index in range(1,5)}}
        if photo:
            fields["photo"]=self.photo()
        return fields

    def test_email_optional_with_signed_versioned_policies_and_required_photo(self):
        response=self.post("/intake",self.fields())
        self.assertEqual(response.status_code,302)
        with self.app.app_context():
            row=dict(get_db().execute("SELECT * FROM intakes").fetchone())
            self.assertEqual(row["email"],"")
            self.assertTrue(row["photo"])
            self.assertEqual(row["policy_version"],POLICY_VERSION)
            self.assertEqual(row["policies_accepted_at"],row["acceptance_signed_at"])
            self.assertTrue(all(row["policy_"+str(index)] for index in range(1,5)))
            validate_intake_policy(row)

    def test_workshop_keeps_optional_device_fields_visible_and_preserves_partial_details(self):
        html=self.client.get("/intake").get_data(as_text=True)
        self.assertIn("data-intake-device",html)
        self.assertIn('name="brand"',html)
        fields=self.fields("staff")
        fields.update(model="",problem="")
        self.assertEqual(self.post("/intake",fields).status_code,302)
        with self.app.app_context():
            row=get_db().execute("SELECT * FROM intakes").fetchone()
            self.assertIsNone(row["repair_id"])
            self.assertEqual(row["brand"],"Motorola")
            self.assertEqual(row["model"],"")
            self.assertEqual(row["device_type"],"phone")

    def test_workshop_accepts_completely_empty_device_fields_but_not_missing_photo(self):
        fields=self.fields("staff",False)
        for key in ("device_type","brand","model","problem"):
            fields.pop(key)
        denied=self.post("/intake",fields)
        self.assertEqual(denied.status_code,422)
        self.assertIn("photo de l’appareil est obligatoire",denied.get_data(as_text=True))
        fields["photo"]=self.photo()
        self.assertEqual(self.post("/intake",fields).status_code,302)

    def test_self_completion_requires_device_essentials_and_retains_photo_on_retry(self):
        fields=self.fields()
        fields["brand"]=""
        denied=self.post("/intake",fields)
        self.assertEqual(denied.status_code,422)
        self.assertIn("/intake/draft-photo",denied.get_data(as_text=True))
        with self.client.session_transaction() as saved:
            original=saved["intake_photo_draft"]["name"]
        preview=self.client.get("/intake/draft-photo?name=foreign.jpg")
        self.assertEqual(preview.status_code,200)
        preview.close()
        final=self.post("/intake",self.fields(photo=False))
        self.assertEqual(final.status_code,302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT photo FROM intakes").fetchone()[0],original)
        self.assertEqual(len(list(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())),1)
        self.assertEqual(self.client.get("/intake/draft-photo").status_code,404)

    def test_draft_photo_is_private_and_removed_when_customer_returns_to_workshop(self):
        fields=self.fields()
        fields["brand"]=""
        self.assertEqual(self.post("/intake",fields).status_code,422)
        outsider=self.app.test_client()
        outsider.get("/")
        self.assertEqual(outsider.get("/intake/draft-photo").status_code,403)
        self.assertEqual(len(list(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())),1)
        self.assertEqual(self.post("/intake/exit",{"return_code":"9030"}).status_code,302)
        self.assertEqual(list(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),[])
        self.client.get("/intakes")
        self.post("/intake/start",{"kind":"intake"})
        self.assertEqual(self.post("/intake",self.fields(photo=False)).status_code,422)

    def test_switching_draft_context_discards_only_abandoned_photo(self):
        from montek.intake import _prepare_photo
        from montek.photos import save_photo
        with self.app.test_request_context():
            original=self.photo()[0].getvalue()
            existing=save_photo(original)
            abandoned=save_photo(original)
            from flask import session
            import time
            session["intake_photo_draft"]={"context":"complete:other","name":abandoned,"at":time.time()}
            self.assertEqual(_prepare_photo("complete:current",existing),existing)
            self.assertTrue((Path(self.app.config["UPLOAD_FOLDER"])/existing).is_file())
            self.assertFalse((Path(self.app.config["UPLOAD_FOLDER"])/abandoned).exists())
            self.assertNotIn("intake_photo_draft",session)

    def test_each_policy_and_diagnostic_consent_are_required_server_side(self):
        for key in ["policy_"+str(index) for index in range(1,5)]+["diagnostic_consent"]:
            fields=self.fields(photo=key=="policy_1")
            fields.pop(key)
            self.assertEqual(self.post("/intake",fields).status_code,422,key)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM intakes").fetchone()[0],0)

    def test_optional_email_is_still_validated_when_provided_and_signature_mandatory(self):
        fields=self.fields()
        fields["email"]="invalid"
        self.assertEqual(self.post("/intake",fields).status_code,422)
        fields=self.fields(photo=False)
        fields["acceptance_signature"]=""
        self.assertEqual(self.post("/intake",fields).status_code,422)

    def test_badge_review_acknowledges_once_without_deleting_intake(self):
        self.assertEqual(self.post("/intake",self.fields()).status_code,302)
        self.assertEqual(self.post("/intake/exit",{"return_code":"9030"}).status_code,302)
        with self.app.test_request_context():
            self.assertEqual(new_self_completed_count(),1)
        page=self.client.get("/intakes").get_data(as_text=True)
        self.assertIn('action="/intakes/1/review"',page)
        self.assertEqual(self.post("/intakes/1/review",{}).status_code,302)
        self.assertEqual(self.post("/intakes/1/review",{}).status_code,302)
        with self.app.test_request_context():
            self.assertEqual(new_self_completed_count(),0)
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM intakes").fetchone()[0],1)

    def test_three_receipts_have_unique_ids_billing_signature_and_no_photos(self):
        self.assertEqual(self.post("/intake",self.fields()).status_code,302)
        for width in ("56","58","80"):
            html=self.client.get("/intake/print?paper="+width).get_data(as_text=True)
            for copy in (1,2,3):
                self.assertIn('data-receipt-copy="'+str(copy)+'"',html)
            self.assertEqual(html.count('class="receipt-signature-drawing"'),3)
            self.assertEqual(html.count('class="receipt-qr-code"'),3)
            self.assertEqual(html.count('id="receipt-client-title"'),1)
            self.assertEqual(html.count('id="receipt-client-title-2"'),1)
            self.assertNotIn('id="qr-path"',html)
            self.assertIn("35,00 $",html)
            self.assertIn("Non payé",html)
            self.assertIn("À établir",html)
            self.assertNotIn("<img",html)

    def test_receipt_separates_diagnostic_and_estimated_repair_payment(self):
        self.assertEqual(self.post("/intake",self.fields()).status_code,302)
        self.post("/intake/exit",{"return_code":"9030"})
        def expected_payments():
            from montek.repair_billing import billing_summary
            with self.app.app_context():
                row=dict(get_db().execute("SELECT * FROM repairs WHERE id=1").fetchone())
                summary=billing_summary(row)
            return {**{'expected_'+flag:str(int(summary[flag])) for flag in ('diagnostic_paid','repair_paid')},
                    **{'expected_'+flag+'_at':row[flag+'_at'] for flag in ('diagnostic_paid','repair_paid')}}
        response=self.post("/repairs/1/billing",{"estimated_price":"120","diagnostic_paid":"1",
                                                  "repair_paid":"0","expected_amount":"",**expected_payments()})
        self.assertEqual(response.status_code,302)
        html=self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertIn("120,00 $",html)
        self.assertIn("35,00 $ · Payé",html)
        self.assertIn("120,00 $ · Non payée",html)
        self.post("/repairs/1/billing",{"diagnostic_paid":"0","repair_paid":"1","expected_amount":"12000",**expected_payments()})
        html=self.client.get("/repairs/1/receipt").get_data(as_text=True)
        self.assertIn("35,00 $ · Non payé",html)
        self.assertIn("120,00 $ · Payée",html)

    def test_legacy_schema_migrates_idempotently_without_fabricated_consent(self):
        connection=sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE intakes(id INTEGER PRIMARY KEY,first_name TEXT)")
        connection.execute("INSERT INTO intakes VALUES(1,'Legacy')")
        init_intake_schema(connection)
        init_intake_schema(connection)
        connection.row_factory=sqlite3.Row
        row=dict(connection.execute("SELECT * FROM intakes").fetchone())
        for key,value in INTAKE_LEGACY_DEFAULTS.items():
            self.assertEqual(row[key],value)
        validate_intake_policy(row)
        row["diagnostic_consent"]=1
        with self.assertRaises(ValueError):
            validate_intake_policy(row)
        connection.close()


if __name__=="__main__":
    unittest.main()
