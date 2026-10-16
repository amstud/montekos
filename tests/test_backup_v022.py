import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from montek import create_app
from montek.backup import export_data,restore_data
from montek.db import get_db
from montek.intake_policy import INTAKE_LEGACY_DEFAULTS,POLICY_VERSION
from montek.photos import save_photo
from montek.services import create_repair

STAMP="2026-10-13T12:00:00+00:00"


class BackupV022Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"backup-v022",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),"UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.context=self.app.app_context()
        self.context.push()
        connection=get_db()
        for user_id,name,role in ((1,"Admin","admin"),(2,"Tech","technician")):
            connection.execute("INSERT INTO users(id,name,username,password_hash,role,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                               (user_id,name,name.lower(),"test-only-hash",role,STAMP,STAMP))
        raw=io.BytesIO()
        with Image.new("RGB",(30,20),"orange") as image:
            image.save(raw,"PNG")
        photo=save_photo(raw.getvalue())
        self.repair_id=create_repair({"client":"Test","contact":"5145550100","model":"Tablet",
            "problem":"Screen","accessories":"","location":"A1","due":"2030-01-01","photo":photo})
        connection.execute("UPDATE repairs SET estimated_price=12000,diagnostic_paid=1,diagnostic_paid_at=?,repair_paid=1,repair_paid_at=?,repair_paid_amount=12000 WHERE id=?",(STAMP,STAMP,self.repair_id))
        connection.execute("""INSERT INTO intakes(last_name,first_name,phone,email,received_at,repair_id,photo,
            completion,policy_version,policies_accepted_at,diagnostic_consent,policy_1,policy_2,policy_3,policy_4,acceptance_signature,acceptance_signed_at)
            VALUES('Test','Sam','5145550100','',?,?,?,'customer',?,?,1,1,1,1,1,?,?)""",
            (STAMP,self.repair_id,photo,POLICY_VERSION,STAMP,json.dumps([[[.1,.4],[.2,.3],[.3,.5]]]),STAMP))
        connection.execute("INSERT INTO tasks(id,title,owner,due,owner_user_id,creator_user_id) VALUES(1,'Repair','Admin','2030-01-01',1,1)")
        connection.executemany("INSERT INTO task_assignees(task_id,user_id) VALUES(1,?)",[(1,),(2,)])
        connection.execute("INSERT INTO daily_templates(id,title,assigned_user_id,created_by,created_at,updated_at) VALUES(1,'Daily',1,1,?,?)",(STAMP,STAMP))
        connection.executemany("INSERT INTO daily_assignees(template_id,user_id) VALUES(1,?)",[(1,),(2,)])
        connection.execute("INSERT INTO team_messages(id,sender_id,sender_name,body,created_at) VALUES(1,1,'Admin','Private team note',?)",(STAMP,))
        connection.execute("INSERT INTO team_message_recipients(message_id,user_id,read_at) VALUES(1,2,?)",(STAMP,))
        connection.commit()

    def tearDown(self):
        self.context.pop()
        self.temp.cleanup()

    def test_roundtrip_keeps_consents_payments_multiple_assignees_and_private_messages(self):
        before=export_data()
        restore_data(copy.deepcopy(before))
        after=export_data()
        for table in ("task_assignees","daily_assignees","team_messages","team_message_recipients"):
            self.assertEqual(after["tables"][table],before["tables"][table],table)
        for key in ("estimated_price","diagnostic_paid","diagnostic_paid_at","repair_paid","repair_paid_at","repair_paid_amount"):
            self.assertEqual(after["tables"]["repairs"][0][key],before["tables"]["repairs"][0][key])
        for key in INTAKE_LEGACY_DEFAULTS:
            self.assertEqual(after["tables"]["intakes"][0][key],before["tables"]["intakes"][0][key])

    def test_legacy_missing_new_tables_derives_assignments_without_replaying_migrations(self):
        payload=export_data()
        for table in ("task_assignees","daily_assignees","team_messages","team_message_recipients"):
            payload["tables"].pop(table)
        for row in payload["tables"]["repairs"]:
            for key in ("estimated_price","diagnostic_paid","diagnostic_paid_at","repair_paid","repair_paid_at","repair_paid_amount"):
                row.pop(key)
        for row in payload["tables"]["intakes"]:
            for key in INTAKE_LEGACY_DEFAULTS:
                row.pop(key)
        restore_data(payload)
        after=export_data()["tables"]
        self.assertEqual(after["task_assignees"],[{"task_id":1,"user_id":1}])
        self.assertEqual(after["daily_assignees"],[{"template_id":1,"user_id":1}])
        self.assertEqual(after["team_messages"],[])
        self.assertEqual(after["repairs"][0]["diagnostic_paid"],0)
        self.assertIsNone(after["repairs"][0]["repair_paid_amount"])
        for key,value in INTAKE_LEGACY_DEFAULTS.items():
            self.assertEqual(after["intakes"][0][key],value)

    def test_foreign_workshop_drops_all_account_assignments_and_private_messages(self):
        payload=export_data()
        payload["workshop_id"]="a"*32 if payload["workshop_id"]!="a"*32 else "b"*32
        restore_data(payload)
        result=export_data()["tables"]
        for table in ("task_assignees","daily_assignees","team_messages","team_message_recipients"):
            self.assertEqual(result[table],[],table)
        self.assertIsNone(result["tasks"][0]["owner_user_id"])
        self.assertIsNone(result["daily_templates"][0]["assigned_user_id"])

    def test_foreign_legacy_single_assignments_do_not_reappear(self):
        payload=export_data()
        payload.pop("workshop_id")
        payload["tables"].pop("task_assignees")
        payload["tables"].pop("daily_assignees")
        restore_data(payload)
        result=export_data()["tables"]
        self.assertEqual(result["task_assignees"],[])
        self.assertEqual(result["daily_assignees"],[])

    def test_missing_accounts_drop_join_rows_and_preserve_sender_snapshot_without_misdelivery(self):
        payload=export_data()
        payload["tables"]["task_assignees"].append({"task_id":1,"user_id":999})
        payload["tables"]["daily_assignees"].append({"template_id":1,"user_id":999})
        payload["tables"]["team_messages"][0]["sender_id"]=999
        payload["tables"]["team_message_recipients"].append({"message_id":1,"user_id":999,"read_at":""})
        restore_data(payload)
        result=export_data()["tables"]
        self.assertEqual(len(result["task_assignees"]),2)
        self.assertEqual(len(result["daily_assignees"]),2)
        self.assertIsNone(result["team_messages"][0]["sender_id"])
        self.assertEqual(result["team_messages"][0]["sender_name"],"Admin")
        self.assertEqual(len(result["team_message_recipients"]),1)

    def test_invalid_payments_consents_and_private_messages_fail_atomically(self):
        original=export_data()
        mutations=[("repairs","diagnostic_paid",2),("repairs","diagnostic_paid_at",""),
            ("repairs","estimated_price",-1),("repairs","repair_paid_amount",11999),
            ("repairs","repair_paid",0),("repairs","repair_paid_at","invalid"),
            ("intakes","policy_1",0),("intakes","policy_version",""),
            ("team_messages","body"," "),("team_messages","created_at","2026-10-13"),
            ("team_message_recipients","read_at","invalid")]
        for table,key,value in mutations:
            payload=copy.deepcopy(original)
            payload["tables"][table][0][key]=value
            with self.assertRaises(ValueError,msg=table+"."+key):
                restore_data(payload)
            self.assertEqual(export_data(),original,table+"."+key)

    def test_dangling_assignment_parent_rolls_back_including_photos(self):
        original=export_data()
        original_files=set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir())
        changed=copy.deepcopy(original)
        changed["tables"]["task_assignees"].append({"task_id":999,"user_id":1})
        with self.assertRaises(ValueError):
            restore_data(changed)
        self.assertEqual(export_data(),original)
        self.assertEqual(set(Path(self.app.config["UPLOAD_FOLDER"]).iterdir()),original_files)


if __name__=="__main__":
    unittest.main()
