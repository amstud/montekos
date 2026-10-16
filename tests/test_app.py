import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from flask import template_rendered
from PIL import Image
from montek import create_app
from montek.db import get_db
from montek.services import one,quote
from montek.backup import export_data
SIGNATURE=json.dumps([[[0.1,0.4],[0.2,0.3],[0.3,0.5],[0.5,0.2]]])

class MontekTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.database=str(Path(self.temp.name)/"test.sqlite")
        self.app=create_app({"TESTING":True,"SECRET_KEY":"test","DATABASE":self.database,
                             "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
        self.post("/repairs/new",{"client":"Alex","contact":"alex@example.com","model":"Dell XPS",
            "problem":"Ne charge pas","location":"A1","due":"2030-01-01"})
        self.initial_photos=set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())
    def tearDown(self):
        self.temp.cleanup()
    def post(self,url,data=None):
        fields={**(data or {}),"csrf_token":self.csrf}
        if url=="/repairs/new" and "photo" not in fields:
            fields["photo"]=self.photo_upload()
        # Flask closes multipart streams. Give each request its own copy so a
        # retry can intentionally reuse the original fixture data.
        for key,value in list(fields.items()):
            if isinstance(value,tuple) and value and isinstance(value[0],io.BytesIO):
                fields[key]=(io.BytesIO(value[0].getvalue()),*value[1:])
        response=self.client.post(url,data=fields)
        # Werkzeug can spool large multipart test bodies to a temporary file.
        response.request.environ["wsgi.input"].close()
        return response
    def add_item(self,part="80",shipping="15",hours="1"):
        return self.post("/repairs/1/items",{"label":"Batterie","part":part,"shipping":shipping,
            "hours":hours,"rate":"75","other":"0","credit":"0","source":"Fournisseur"})
    def start_customer(self,kind="intake",repair_id=None):
        contexts=[]
        def capture(sender,template,context,**extra):
            contexts.append(context)
        template_rendered.connect(capture,self.app)
        try:
            page="/repairs/1/signatures" if kind=="exit" else "/intakes"
            response=self.client.get(page)
        finally:
            template_rendered.disconnect(capture,self.app)
        self.assertEqual(response.status_code,200)
        code=contexts[-1]["return_code"]
        data={"kind":kind}
        if repair_id:
            data["repair_id"]=str(repair_id)
        self.assertEqual(self.post("/intake/start",data).status_code,302)
        return code
    def customer_data(self,completion="customer"):
        return {"last_name":"Test","first_name":"Sam","phone":"5145550100","email":"sam@example.com",
            "address":"Montréal","completion":completion,"device_type":"tablet","brand":"Samsung",
            "model":"Galaxy Tab","serial":"SER-1","problem":"Écran brisé","accessories":"Chargeur",
            "acceptance_signature":SIGNATURE,"photo":self.photo_upload(),
            "policy_1":"1","policy_2":"1","policy_3":"1","policy_4":"1","diagnostic_consent":"1"}
    def photo_upload(self,color="blue"):
        stream=io.BytesIO()
        Image.new("RGB",(48,32),color).save(stream,format="PNG")
        stream.seek(0)
        return stream,"device.png"
    def test_all_pages(self):
        for url in ("/","/tools","/repairs","/repairs/new","/repairs/1","/clients","/clients/1",
                    "/tasks","/stock","/messages?repair_id=1",
                    "/qr","/reports","/settings","/repairs/1/quote","/repairs/1/label",
                    "/diagnostics","/repairs/1/diagnosis"):
            response=self.client.get(url)
            self.assertEqual(response.status_code,200,url)
    def test_quote_and_new_approval(self):
        self.add_item()
        with self.app.app_context():
            self.assertEqual(quote(one("repairs",1))["total"],19546)
        self.post("/repairs/1/approve")
        self.add_item("20","0","0")
        with self.app.app_context():
            self.assertEqual(quote(one("repairs",1))["total"],21845)
            self.assertEqual(one("repairs",1)["approved"],0)
    def test_invalid_costs_and_credit(self):
        for value in ("-1","NaN","Infinity","hello"):
            self.add_item(part=value)
        self.post("/repairs/1/items",{"label":"Test","credit":"100","part":"0"})
        with self.app.app_context():
            self.assertEqual(len(quote(one("repairs",1))["items"]),0)
    def test_delete_revokes_approval(self):
        self.add_item()
        self.post("/repairs/1/approve")
        self.post("/repairs/1/items/1/remove")
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["approved"],0)
    def test_stock_does_not_go_negative_and_order_received_once(self):
        self.post("/stock",{"name":"SSD","qty":"1","minimum":"1","cost":"40"})
        self.post("/stock/1/move",{"direction":"out","qty":"2","reason":"Test"})
        with self.app.app_context():
            self.assertEqual(one("stock",1)["qty"],1)
        self.post("/stock/order",{"stock_id":"1","qty":"3","supplier":"Test"})
        self.post("/stock/orders/1/receive")
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            self.assertEqual(one("stock",1)["qty"],4)
    def test_tasks_and_client_update(self):
        self.post("/tasks",{"title":"Rappeler","owner":"Hashim","due":"2030-01-01","priority":"urgent","repair_id":"1"})
        self.post("/tasks/1/toggle")
        self.post("/clients/1",{"name":"Alex Test","contact":"new@example.com","language":"en","notes":"Client"})
        with self.app.app_context():
            self.assertEqual(one("tasks",1)["done"],1)
            self.assertEqual(one("repairs",1)["client"],"Alex Test")
    def test_qr_device_and_location(self):
        response=self.client.get("/qr/image?payload=MONTEK:DEVICE:1")
        self.assertEqual(response.status_code,200)
        self.assertIn(b"<svg",response.data)
        self.post("/qr/resolve",{"payload":"MONTEK:LOCATION:B2","repair_id":"1"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["location"],"B2")
        response=self.post("/qr/resolve",{"payload":"MONTEK:DEVICE:1"})
        self.assertTrue(response.location.endswith("/repairs/1"))
    def test_photo_backup_restore(self):
        photo=io.BytesIO()
        Image.new("RGB",(40,40),"red").save(photo,format="PNG")
        photo.seek(0)
        self.post("/repairs/1/photo",{"photo":(photo,"test.png")})
        response=self.client.get("/backup")
        payload=json.loads(response.data)
        self.assertEqual(len(payload["photos"]),1)
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(response.data),"backup.json")})
        with self.app.app_context():
            self.assertTrue(one("repairs",1)["photo"].endswith(".jpg"))
    def test_invalid_backup_preserves_data(self):
        with self.app.app_context():
            payload=export_data()
        payload["tables"]["quote_items"].append({
            "id":1,"repair_id":999,"label":"Invalid","part":0,"shipping":0,"labor":0,
            "other":0,"credit":0,"hours":"0","rate":0,"source":""})
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(payload).encode()),"test.json")})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["model"],"Dell XPS")
    def test_settings_keep_existing_quote_rates(self):
        self.post("/settings",{"shop":"Montek","hourly_rate":"85","tps":"0","tvq":"0","language":"fr"})
        self.add_item()
        with self.app.app_context():
            self.assertEqual(quote(one("repairs",1))["total"],19546)
    def test_messages_csv_csrf_and_html(self):
        self.assertIn(b"Hello",self.client.get("/messages?repair_id=1&language=en").data)
        self.assertEqual(self.client.get("/reports/export").status_code,200)
        self.assertEqual(self.client.post("/repairs/1/approve").status_code,400)
        self.post("/clients/1",{"name":"<script>alert(1)</script>","language":"fr"})
        html=self.client.get("/clients/1").get_data(as_text=True)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>alert(1)</script>",html)
    def test_lan_requires_pin(self):
        app=create_app({"TESTING":True,"SECRET_KEY":"test","DATABASE":self.database,
                        "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos"),"LAN_PIN":"123456"})
        client=app.test_client()
        self.assertEqual(client.get("/").status_code,302)
        client.get("/login")
        with client.session_transaction() as session:
            token=session["csrf_token"]
        client.post("/login",data={"pin":"123456","csrf_token":token})
        self.assertEqual(client.get("/").status_code,200)

    def test_device_identity_and_brand_search(self):
        self.post("/repairs/new",{"client":"Sam","brand":"Samsung","model":"Galaxy Tab S9",
            "device_type":"tablet","problem":"Écran fissuré","location":"B2","due":"2030-01-01"})
        with self.app.app_context():
            repair=one("repairs",2)
            self.assertEqual((repair["device_type"],repair["brand"],repair["model"]),
                             ("tablet","Samsung","Galaxy Tab S9"))
        self.assertIn("Galaxy Tab S9",self.client.get("/repairs?q=Samsung").get_data(as_text=True))
        self.post("/repairs/new",{"client":"Sam","model":"Invalid","device_type":"invalid",
            "problem":"Test","location":"A1","due":"2030-01-01"})
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],2)

    def test_optional_diagnostics_and_resume(self):
        response=self.post("/repairs/1/workflow",{"stage":"diagnostic","action":"skip"})
        self.assertTrue(response.location.endswith("#quote-editor"))
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["prediagnostic_state"],"pending")
            self.assertEqual(repair["diagnostic_state"],"skipped")
        # Les choix persistent après un nouveau démarrage de l'application.
        restarted=create_app({"TESTING":True,"SECRET_KEY":"test","DATABASE":self.database,
                              "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        with restarted.app_context():
            self.assertEqual(one("repairs",1)["diagnostic_state"],"skipped")
            self.assertEqual(one("repairs",1)["prediagnostic_state"],"pending")
        self.add_item()
        with self.app.app_context():
            self.assertEqual(len(quote(one("repairs",1))["items"]),1)
        self.post("/repairs/1/workflow",{"stage":"diagnostic","action":"resume"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnostic_state"],"pending")

    def test_technical_diagnosis_is_not_erased_by_device_update(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Batterie défectueuse",
            "diagnosis_tests":"Chargeur testé","diagnosis_action":"Remplacer la batterie"})
        self.post("/repairs/1/update",{"status":"À diagnostiquer","location":"C1","due":"2030-02-01",
            "device_type":"laptop","brand":"Dell","model":"XPS 13","problem":"Ne charge pas"})
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["diagnosis"],"Batterie défectueuse")
            self.assertEqual(repair["diagnosis_tests"],"Chargeur testé")
            self.assertEqual(repair["diagnostic_state"],"completed")
        self.post("/repairs/1/workflow",{"stage":"diagnostic","action":"skip"})
        self.post("/repairs/1/diagnosis",{"diagnosis":"Batterie à remplacer"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnostic_state"],"completed")
        self.add_item(); self.post("/repairs/1/approve")
        self.post("/repairs/1/update",{"status":"Remis","location":"C1","due":"2030-02-01",
            "final_price":"195.46","confirm_handover":"yes"})
        self.post("/repairs/1/diagnosis",{"diagnosis":"Modification interdite"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnosis"],"Batterie à remplacer")

    def test_legacy_backup_and_new_workflow_roundtrip(self):
        with self.app.app_context():
            payload=export_data()
        for row in payload["tables"]["repairs"]:
            for key in ("device_type","brand","prediagnostic_state","diagnostic_state","diagnosis_tests","diagnosis_action"):
                row.pop(key)
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(payload).encode()),"v02.json")})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["device_type"],"other")
        self.post("/repairs/1/workflow",{"stage":"diagnostic","action":"skip"})
        backup=self.client.get("/backup").data
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(backup),"v03.json")})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["diagnostic_state"],"skipped")

    def test_quick_status_preserves_details_and_requires_final_price(self):
        self.post("/repairs/1/diagnosis",{"diagnosis":"Batterie","diagnosis_tests":"Chargeur testé"})
        self.post("/repairs/1/status",{"status":"Prêt","expected_status":"À diagnostiquer"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"À diagnostiquer")
        self.add_item(); self.post("/repairs/1/approve")
        response=self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation",
            "return_to":"/repairs?active=1","final_price":"195.46"})
        self.assertTrue(response.location.endswith("/repairs/1#pickup-followup"))
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["status"],"Prêt")
            self.assertEqual(repair["location"],"A1")
            self.assertEqual(repair["due"],"2030-01-01")
            self.assertEqual(repair["diagnosis"],"Batterie")
            self.assertEqual(repair["diagnosis_tests"],"Chargeur testé")
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"En réparation"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"Prêt")
        response=self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt",
            "return_to":"https://external.example/","confirm_handover":"yes"})
        self.assertTrue(response.location.endswith("/repairs/1"))
        self.assertEqual(self.client.post("/repairs/1/status",data={"status":"Prêt"}).status_code,400)

    def test_dashboard_priorities_and_counter_filters(self):
        self.post("/tasks",{"title":"Priorité urgente","owner":"Équipe","due":"2030-01-01","priority":"urgent"})
        self.post("/tasks",{"title":"À faire plus tard","owner":"Équipe","due":"2030-01-01","priority":"normal"})
        self.post("/tasks",{"title":"Tâche en retard","owner":"Équipe","due":"2020-01-01","priority":"normal"})
        html=self.client.get("/").get_data(as_text=True)
        self.assertIn("Priorité urgente",html)
        self.assertIn("Tâche en retard",html)
        self.assertNotIn("À faire plus tard",html)
        self.assertNotIn('class="launchpad"',html)
        self.assertNotIn('class="quick-links"',html)
        self.add_item(); self.post("/repairs/1/approve")
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"En réparation",
            "final_price":"195.46","confirm_handover":"yes"})
        self.assertNotIn("Dell XPS",self.client.get("/repairs?active=1").get_data(as_text=True))
        self.assertNotIn("Dell XPS",self.client.get("/repairs?late=1").get_data(as_text=True))

    def test_ready_requires_price_on_both_update_paths_and_invalid_price_is_rejected(self):
        self.add_item();self.post("/repairs/1/approve")
        for url,data in (("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation"}),
                         ("/repairs/1/update",{"status":"Prêt","location":"B1","due":"2030-01-01"})):
            response=self.post(url,data)
            self.assertEqual(response.status_code,422)
            with self.app.app_context():
                self.assertEqual(one("repairs",1)["status"],"En réparation")
                self.assertEqual(one("repairs",1)["location"],"A1")
            self.post(url,{**data,"final_price":"-1"})
            with self.app.app_context():
                self.assertIsNone(one("repairs",1)["final_price"])
        self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation","final_price":"0"})
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual((repair["status"],repair["final_price"]),("Prêt",0))
        self.add_item("10","0","0")
        with self.app.app_context():
            self.assertIsNone(one("repairs",1)["final_price"])
            self.assertEqual(one("repairs",1)["approved"],0)

    def test_handover_signature_or_explicit_confirmation_and_automatic_dates(self):
        self.add_item();self.post("/repairs/1/approve")
        self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation","final_price":"200"})
        response=self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt"})
        self.assertEqual(response.status_code,422)
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["handed_over_at"],"")
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt","exit_signature":SIGNATURE})
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["status"],"Remis")
            self.assertEqual(repair["handover_override"],"")
            self.assertTrue(repair["exit_signature"])
            self.assertIsNotNone(datetime.fromisoformat(repair["handed_over_at"]).tzinfo)
            self.assertGreaterEqual(repair["handed_over_at"],repair["exit_signed_at"])
        # Repeating the same final status does not fabricate a later exit time.
        with self.app.app_context():
            stamp=one("repairs",1)["handed_over_at"]
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"Remis"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["handed_over_at"],stamp)

    def test_unsigned_handover_override_is_audited_and_update_is_atomic(self):
        self.add_item();self.post("/repairs/1/approve")
        self.post("/repairs/1/update",{"status":"Remis","location":"B1","due":"invalid",
            "final_price":"100","confirm_handover":"yes"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"En réparation")
        self.post("/repairs/1/update",{"status":"Remis","location":"B1","due":"2030-01-01",
            "final_price":"100","confirm_handover":"yes"})
        with self.app.app_context():
            repair=one("repairs",1)
            self.assertEqual(repair["handover_override"],repair["handed_over_at"])
            descriptions=[r[0] for r in get_db().execute("SELECT description FROM events WHERE repair_id=1")]
            self.assertIn("Remise sans signature de sortie confirmée par l’équipe",descriptions)

    def test_changed_final_price_invalidates_existing_exit_signature(self):
        self.add_item();self.post("/repairs/1/approve")
        self.post("/repairs/1/status",{"status":"Prêt","expected_status":"En réparation","final_price":"200"})
        self.post("/repairs/1/signatures",{"kind":"exit","signature":SIGNATURE})
        # The signature captured for $200 cannot silently authorize a $210 handover.
        response=self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt","final_price":"210"})
        self.assertEqual(response.status_code,422)
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["final_price"],20000)
            self.assertEqual(one("repairs",1)["status"],"Prêt")
        self.post("/repairs/1/price",{"expected_status":"Prêt","expected_price":"20000","final_price":"210","confirm_price":"yes"})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["exit_signature"],"")
            self.assertEqual(one("repairs",1)["exit_signed_at"],"")
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"Prêt","exit_signature":SIGNATURE})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["status"],"Remis")

    def test_signatures_reject_malformed_or_empty_vectors(self):
        for value in ("[]",json.dumps([[[0,0],[2,1]]]),'[[[NaN,0],[0.5,0.5]]]','[[[0.1,0.1],[0.1,0.1]]]'):
            self.post("/repairs/1/signatures",{"kind":"acceptance","signature":value})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["acceptance_signature"],"")
        self.post("/repairs/1/signatures",{"kind":"acceptance","signature":SIGNATURE})
        with self.app.app_context():
            self.assertTrue(one("repairs",1)["acceptance_signed_at"])

    def test_full_customer_intake_is_isolated_and_receipt_qr_is_scoped(self):
        code=self.start_customer()
        for url in ("/","/repairs","/repairs/1","/intakes","/settings","/backup","/qr/image?payload=MONTEK:DEVICE:1"):
            self.assertEqual(self.client.get(url).status_code,302,url)
        self.assertEqual(self.post("/intake",self.customer_data()).status_code,302)
        self.assertEqual(self.client.get("/intake/receipt").status_code,200)
        qr=self.client.get("/intake/qr?repair_id=1")
        self.assertEqual(qr.status_code,200)
        self.assertIn(b"<svg",qr.data)
        self.post("/intake",self.customer_data())
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],2)
            repair=one("repairs",2)
            client=one("clients",repair["client_id"])
            self.assertEqual((client["last_name"],client["first_name"],client["phone"],client["email"]),
                ("Test","Sam","5145550100","sam@example.com"))
            self.assertEqual(repair["created_at"],repair["intake_at"])
            self.assertTrue(repair["acceptance_signature"])
        self.assertEqual(self.post("/intake/exit",{"return_code":"wrong"}).status_code,422)
        self.assertEqual(self.client.get("/repairs").status_code,302)
        self.assertEqual(self.post("/intake/exit",{"return_code":code}).status_code,302)
        self.assertEqual(self.client.get("/repairs").status_code,200)
        self.assertEqual(self.client.get("/intake/qr").status_code,403)

    def test_contact_only_intake_staff_completion_preserves_entry_date_and_is_once(self):
        code=self.start_customer()
        data=self.customer_data("staff")
        self.post("/intake",data)
        with self.app.app_context():
            intake=one("intakes",1)
            received=intake["received_at"]
            self.assertIsNone(intake["repair_id"])
            self.assertEqual(intake["model"],"Galaxy Tab")
            original_signature=intake["acceptance_signature"]
            original_signed_at=intake["acceptance_signed_at"]
        self.assertEqual(self.client.get("/intake/qr").status_code,404)
        self.post("/intake/exit",{"return_code":code})
        completion={"device_type":"laptop","brand":"Lenovo","model":"ThinkPad","problem":"Ne démarre pas",
            "serial":"S2","accessories":"Chargeur","due":"2030-01-01","location":"B2","acceptance_signature":SIGNATURE}
        self.post("/intakes/1/complete",{**completion,"acceptance_signature":""})
        self.post("/intakes/1/complete",completion)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],2)
            repair=one("repairs",2)
            self.assertEqual((repair["intake_at"],repair["created_at"]),(received,received))
            self.assertEqual(one("intakes",1)["repair_id"],2)
            self.assertEqual((repair["acceptance_signature"],repair["acceptance_signed_at"]),
                             (original_signature,original_signed_at))

    def test_acceptance_signature_required_before_either_customer_submission(self):
        self.start_customer()
        for completion in ("customer","staff"):
            response=self.post("/intake",{**self.customer_data(completion),"acceptance_signature":""})
            self.assertEqual(response.status_code,422)
            with self.app.app_context():
                self.assertEqual(get_db().execute("SELECT count(*) FROM intakes").fetchone()[0],0)
                self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],1)

    def test_staff_reception_attaches_sanitized_photo_at_creation(self):
        response=self.post("/repairs/new",{"client":"Casey","model":"Phone","brand":"Apple",
            "problem":"Écran cassé","due":"2030-01-01","photo":self.photo_upload()})
        self.assertEqual(response.status_code,302)
        with self.app.app_context():
            repair=one("repairs",2)
            self.assertTrue(repair["photo"].endswith(".jpg"))
            filename=repair["photo"]
        response=self.client.get(f"/photos/{filename}")
        self.assertEqual(response.status_code,200)
        with Image.open(io.BytesIO(response.data)) as image:
            self.assertEqual((image.format,image.size),("JPEG",(48,32)))
        response.close()

    def test_invalid_creation_photo_keeps_form_and_does_not_create_records(self):
        data={"client":"Casey","model":"Phone","brand":"Apple","problem":"Écran cassé","due":"2030-01-01"}
        for photo in ((io.BytesIO(b"not an image"),"device.jpg"),
                      (io.BytesIO(b"x"*(5*1024*1024+1)),"device.png")):
            response=self.post("/repairs/new",{**data,"photo":photo})
            self.assertEqual(response.status_code,422)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],1)
            self.assertEqual(get_db().execute("SELECT count(*) FROM clients").fetchone()[0],1)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),self.initial_photos)

    def test_creation_rolls_back_client_and_retains_owned_photo_for_retry(self):
        return_code=self.start_customer()
        with patch("montek.intake.create_repair",side_effect=ValueError("Création impossible")):
            response=self.post("/intake",{**self.customer_data(),"photo":self.photo_upload()})
        self.assertEqual(response.status_code,422)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM clients").fetchone()[0],1)
            self.assertEqual(get_db().execute("SELECT count(*) FROM intakes").fetchone()[0],0)
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0],1)
        with self.client.session_transaction() as saved:
            draft=saved["intake_photo_draft"]["name"]
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),
                         self.initial_photos|{Path(self.app.config["UPLOAD_FOLDER"])/draft})
        # The retained photo is a session-owned retry draft, not an orphan.
        self.assertEqual(self.post("/intake/exit",{"return_code":return_code}).status_code,302)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),self.initial_photos)

    def test_customer_photo_is_session_scoped_and_propagates_on_staff_completion(self):
        code=self.start_customer()
        self.post("/intake",{**self.customer_data("staff"),"photo":self.photo_upload()})
        response=self.client.get("/intake/photo?intake_id=999&filename=anything.jpg")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["Cache-Control"],"private, no-store")
        response.close()
        with self.app.app_context():
            original=one("intakes",1)["photo"]
            self.assertTrue(original)
        self.assertEqual(self.client.get(f"/photos/{original}").status_code,302)
        self.post("/intake/exit",{"return_code":code})
        self.assertEqual(self.client.get("/intake/photo").status_code,403)
        self.post("/intakes/1/complete",{"device_type":"laptop","brand":"Lenovo","model":"ThinkPad",
            "problem":"Ne démarre pas","due":"2030-01-01","acceptance_signature":"malformed"})
        with self.app.app_context():
            self.assertEqual(one("repairs",2)["photo"],original)
            self.assertEqual(one("repairs",2)["acceptance_signature"],one("intakes",1)["acceptance_signature"])

    def test_full_customer_photo_is_attached_to_new_dossier(self):
        self.start_customer()
        response=self.post("/intake",{**self.customer_data(),"photo":self.photo_upload()})
        self.assertEqual(response.status_code,302)
        with self.app.app_context():
            self.assertEqual(one("repairs",2)["photo"],one("intakes",1)["photo"])
            self.assertTrue(one("repairs",2)["photo"])
        photo_response=self.client.get("/intake/photo")
        self.assertEqual(photo_response.status_code,200)
        photo_response.close()

    def test_invalid_partial_intake_photo_is_atomic(self):
        self.start_customer()
        response=self.post("/intake",{**self.customer_data("staff"),"photo":(io.BytesIO(b"invalid"),"bad.jpg")})
        self.assertEqual(response.status_code,422)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM intakes").fetchone()[0],0)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),self.initial_photos)

    def test_pending_intake_photo_backup_and_creator_roundtrip(self):
        code=self.start_customer()
        self.post("/intake",{**self.customer_data("staff"),"photo":self.photo_upload()})
        self.post("/intake/exit",{"return_code":code})
        self.post("/tasks",{"title":"Réception","created_by":"Nora","owner":"","due":"2030-01-01","priority":"normal"})
        payload=json.loads(self.client.get("/backup").data)
        self.assertEqual(len(payload["photos"]),2)
        original=payload["tables"]["intakes"][0]["photo"]
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(payload).encode()),"v06.json")})
        with self.app.app_context():
            intake=one("intakes",1)
            self.assertTrue(intake["photo"])
            self.assertNotEqual(intake["photo"],original)
            self.assertTrue((Path(self.app.config["UPLOAD_FOLDER"])/intake["photo"]).is_file())
            self.assertEqual((one("tasks",1)["created_by"],one("tasks",1)["owner"]),("Nora",""))
            legacy=export_data()
        legacy["tables"]["intakes"][0].pop("photo")
        legacy["tables"]["tasks"][0].pop("created_by")
        # This legacy intake had no photo; keep the independent repair photo.
        referenced={row["photo"] for row in legacy["tables"]["repairs"] if row["photo"]}
        legacy["photos"]={name:data for name,data in legacy["photos"].items() if name in referenced}
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(legacy).encode()),"v05.json")})
        with self.app.app_context():
            self.assertEqual(one("intakes",1)["photo"],"")
            self.assertEqual(one("tasks",1)["created_by"],"")

    def test_failed_photo_restore_cleans_new_files_and_preserves_existing_data(self):
        self.post("/repairs/1/photo",{"photo":self.photo_upload()})
        existing=set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())
        payload=json.loads(self.client.get("/backup").data)
        payload["tables"]["tasks"].append({"id":1,"repair_id":999,"title":"Invalid",
            "owner":"","created_by":"Nora","due":"2030-01-01","priority":"normal","done":0})
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(payload).encode()),"bad.json")})
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),existing)
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["model"],"Dell XPS")

    def test_task_creator_is_immutable_and_assignment_can_be_cleared(self):
        self.post("/tasks",{"title":"Rappeler","created_by":"Nora","owner":"","due":"2030-01-01","priority":"normal"})
        self.post("/tasks/1/edit",{"title":"Rappeler le client","created_by":"Injected","owner":"Sam","due":"2030-02-01"})
        with self.app.app_context():
            self.assertEqual((one("tasks",1)["created_by"],one("tasks",1)["owner"]),("Nora","Sam"))
        self.post("/tasks/1/edit",{"title":"Rappeler le client","owner":"","due":"2030-02-01"})
        self.post("/tasks",{"title":"Deuxième tâche","owner":"","due":"2030-01-01","priority":"normal"})
        with self.app.app_context():
            self.assertEqual(one("tasks",1)["owner"],"")
            self.assertEqual(one("tasks",2)["created_by"],"Nora")

    def test_scanned_dossier_summary_is_staff_only_and_returns_selected_record(self):
        response=self.client.get("/repairs/1/summary")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json["id"],"1")
        self.assertEqual(response.json["model"],"Dell XPS")
        self.assertNotIn("acceptance_signature",response.json)
        self.assertEqual(self.client.get("/repairs/999/summary").status_code,404)
        self.start_customer()
        self.assertEqual(self.client.get("/repairs/1/summary").status_code,302)

    def test_customer_handover_signature_is_session_scoped(self):
        code=self.start_customer("exit",1)
        self.assertEqual(self.client.get("/intake/handover").status_code,200)
        self.post("/intake/handover",{"signature":SIGNATURE,"repair_id":"999"})
        with self.app.app_context():
            self.assertTrue(one("repairs",1)["exit_signature"])
            self.assertEqual(one("repairs",1)["status"],"À diagnostiquer")
            self.assertEqual(one("repairs",1)["handed_over_at"],"")
        self.post("/intake/exit",{"return_code":code})

    def test_new_signatures_prices_intakes_and_legacy_backup_roundtrip(self):
        code=self.start_customer()
        self.post("/intake",self.customer_data())
        self.post("/intake/exit",{"return_code":code})
        self.add_item();self.post("/repairs/1/approve")
        self.post("/repairs/1/status",{"status":"Remis","expected_status":"En réparation",
            "final_price":"210.25","exit_signature":SIGNATURE})
        backup=self.client.get("/backup").data
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(backup),"v05.json")})
        with self.app.app_context():
            self.assertEqual(one("repairs",1)["final_price"],21025)
            self.assertTrue(one("repairs",1)["exit_signature"])
            self.assertEqual(one("intakes",1)["repair_id"],2)
            payload=export_data()
        payload["tables"].pop("intakes")
        payload["tables"]["settings"]=[r for r in payload["tables"]["settings"] if r["key"]!="ui_language"]
        for row in payload["tables"]["clients"]:
            for key in ("last_name","first_name","phone","email","address"):
                row.pop(key)
        for row in payload["tables"]["repairs"]:
            # A backup predating final prices also predates paid-amount flags.
            # Keeping today's automatic handover payment while deleting its
            # final price would create a corrupt hybrid, not a legacy record.
            for key in ("final_price","intake_at","handed_over_at","acceptance_signature","acceptance_signed_at",
                        "exit_signature","exit_signed_at","handover_override","estimated_price",
                        "diagnostic_paid","diagnostic_paid_at","diagnostic_waived",
                        "repair_paid","repair_paid_at","repair_paid_amount"):
                row.pop(key)
        self.post("/restore",{"confirm":"RESTAURER","backup":(io.BytesIO(json.dumps(payload).encode()),"legacy.json")})
        with self.app.app_context():
            self.assertEqual(one("repairs",2)["model"],"Galaxy Tab")
            self.assertEqual(one("repairs",1)["handed_over_at"],"")
            self.assertIsNone(one("repairs",1)["final_price"])

class MigrationTests(unittest.TestCase):
    def test_previous_database_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"old.sqlite"
            db=sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE repairs(id INTEGER PRIMARY KEY,client TEXT,contact TEXT,model TEXT,problem TEXT,
                accessories TEXT,location TEXT,due TEXT,status TEXT,diagnosis TEXT,approved INTEGER,created_at TEXT);
                CREATE TABLE quote_items(id INTEGER PRIMARY KEY,repair_id INTEGER,label TEXT,part INTEGER,shipping INTEGER,labor INTEGER);
                CREATE TABLE events(id INTEGER PRIMARY KEY,repair_id INTEGER,description TEXT,created_at TEXT);
                INSERT INTO repairs VALUES(1,'Alex','','Dell','Charge','','A1','2030-01-01','En réparation','',1,'2026-01-01');
                INSERT INTO quote_items VALUES(1,1,'Batterie',8000,1500,7500);
            """)
            db.close()
            app=create_app({"TESTING":True,"SECRET_KEY":"test","DATABASE":str(path),
                            "UPLOAD_FOLDER":str(Path(temp)/"photos")})
            with app.app_context():
                self.assertEqual(quote(one("repairs",1))["total"],19546)
                self.assertEqual(one("repairs",1)["approved"],1)
                self.assertIsNotNone(one("repairs",1)["client_id"])

if __name__=="__main__":
    unittest.main()
