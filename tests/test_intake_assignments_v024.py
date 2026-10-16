import copy
import io
import json
import unittest
from PIL import Image

from montek.backup import export_data, restore_data
from montek.db import get_db
from montek.intake import assigned_intakes_for_user, pending_intake_count
from montek.services import create_repair
from tests import test_auth_v012 as account_fixture


class IntakeAssignmentsV024Tests(unittest.TestCase):
    setUp = account_fixture.AccountTests.setUp
    tearDown = account_fixture.AccountTests.tearDown
    post = account_fixture.AccountTests.post
    bootstrap = account_fixture.AccountTests.bootstrap
    create_member = account_fixture.AccountTests.create_member
    login = account_fixture.AccountTests.login
    member = account_fixture.AccountTests.member
    user = account_fixture.AccountTests.user

    def prepare(self):
        self.bootstrap()
        self.tech = self.member("intake-tech")
        self.other = self.member("intake-other")
        self.desk = self.member("intake-desk", "front_desk")
        self.tech_id = self.user("intake-tech")["id"]
        self.other_id = self.user("intake-other")["id"]

    def intake(self, name="PENDING", owner=None, completed=False):
        with self.app.app_context():
            repair_id = create_repair({"client":"Test", "contact":"5145550100", "model":"Tablet",
                "problem":"Screen", "accessories":"", "location":"A1", "due":"2030-01-01"}) if completed else None
            connection = get_db()
            intake_id = connection.execute("""INSERT INTO intakes(last_name,first_name,phone,email,
                received_at,repair_id,assigned_user_id,completion) VALUES(?,'Sam','5145550100','',?,?,?,?)""",
                (name,"2026-10-14T12:00:00+00:00",repair_id,owner,"customer" if completed else "legacy")).lastrowid
            connection.commit()
            return intake_id

    def row(self, intake_id):
        with self.app.app_context():
            return dict(get_db().execute("SELECT * FROM intakes WHERE id=?",(intake_id,)).fetchone())

    def assign(self, intake_id, target, expected="", client=None):
        return self.post(f"/intakes/{intake_id}/assign", {"assigned_user_id":str(target or ""),
            "expected_assignee":str(expected or "")}, client=client)

    def test_combined_count_includes_both_pending_types_once_and_excludes_reviewed(self):
        self.prepare()
        pending = self.intake()
        completed = self.intake("SELF_COMPLETE", completed=True)
        with self.client.session_transaction() as saved:
            account = dict(saved)
        with self.app.test_request_context():
            from flask import session
            session.update(account)
            self.assertEqual(pending_intake_count(),2)
        page=self.client.get("/intakes").get_data(as_text=True)
        self.assertEqual(page.count('action="/intakes/'+str(pending)+'/assign"'),1)
        self.assertEqual(page.count('action="/intakes/'+str(completed)+'/assign"'),1)
        self.assertEqual(self.post(f"/intakes/{completed}/review").status_code,302)
        with self.app.test_request_context():
            from flask import session
            session.update(account)
            self.assertEqual(pending_intake_count(),1)
        self.assertEqual(self.assign(completed,self.tech_id).status_code,409)

    def test_staff_can_assign_reassign_unassign_but_stale_assignment_does_not_overwrite(self):
        self.prepare()
        pending=self.intake()
        self.assertEqual(self.assign(pending,self.tech_id,client=self.desk).status_code,302)
        self.assertEqual(self.assign(pending,self.other_id,client=self.desk).status_code,302)
        with self.desk.session_transaction() as saved:
            self.assertTrue(any("a changé" in message for category,message in saved.get("_flashes",[])))
        self.assertEqual(self.row(pending)["assigned_user_id"],self.tech_id)
        self.assertEqual(self.assign(pending,self.other_id,self.tech_id,client=self.desk).status_code,302)
        self.assertEqual(self.assign(pending,None,self.other_id,client=self.desk).status_code,302)
        self.assertIsNone(self.row(pending)["assigned_user_id"])
        self.assertEqual(self.post(f"/intakes/{pending}/assign",{"assigned_user_id":str(self.tech_id)},client=self.desk).status_code,302)
        self.assertIsNone(self.row(pending)["assigned_user_id"])

    def test_inactive_unknown_and_invalid_members_are_rejected_without_change(self):
        self.prepare()
        pending=self.intake()
        with self.app.app_context():
            get_db().execute("UPDATE users SET active=0 WHERE id=?",(self.other_id,))
            get_db().commit()
        for invalid in (self.other_id,999,"-1","bad","1.0",str(2**63),"1"*5000):
            self.assertEqual(self.assign(pending,invalid,client=self.desk).status_code,302,invalid)
            with self.desk.session_transaction() as saved:
                self.assertTrue(any("membre actif" in message for category,message in saved.get("_flashes",[])))
            self.assertIsNone(self.row(pending)["assigned_user_id"])
        self.assertEqual(self.assign(pending,self.tech_id,client=self.desk).status_code,302)

    def test_technician_reads_only_assigned_pending_intakes_and_cannot_assign_or_complete(self):
        self.prepare()
        own=self.intake("MY_INTAKE",self.tech_id)
        other=self.intake("OTHER_INTAKE",self.other_id)
        completed=self.intake("MY_REVIEW",self.tech_id,completed=True)
        with self.app.app_context():
            assigned=assigned_intakes_for_user(self.tech_id)
            self.assertEqual([row["id"] for row in assigned],[own,completed])
            self.assertEqual(assigned_intakes_for_user(None),[])
        self.assertEqual(self.tech.get(f"/intakes/{own}/assigned").status_code,200)
        self.assertEqual(self.tech.get(f"/intakes/{other}/assigned").status_code,404)
        self.assertEqual(self.tech.get(f"/intakes/{completed}/assigned").status_code,200)
        self.assertEqual(self.assign(own,self.other_id,self.tech_id,client=self.tech).status_code,403)
        self.assertEqual(self.tech.get(f"/intakes/{own}/complete").status_code,403)
        self.assertEqual(self.post(f"/intakes/{completed}/review",client=self.tech).status_code,403)
        self.assertNotIn('>Compléter<',self.tech.get(f"/intakes/{own}/assigned").get_data(as_text=True))
        self.assertEqual(self.post(f"/intakes/{completed}/review",client=self.desk).status_code,302)
        self.assertEqual(self.tech.get(f"/intakes/{completed}/assigned").status_code,404)
        with self.app.app_context():
            self.assertEqual([row["id"] for row in assigned_intakes_for_user(self.tech_id)],[own])

    def test_customer_kiosk_cannot_assign_or_read_team_intakes(self):
        self.prepare()
        pending=self.intake(owner=self.tech_id)
        self.client.get("/intakes")
        self.assertEqual(self.post("/intake/start",{"kind":"intake"}).status_code,302)
        blocked=self.assign(pending,self.other_id,self.tech_id)
        self.assertEqual(blocked.status_code,302)
        self.assertEqual(self.row(pending)["assigned_user_id"],self.tech_id)
        self.assertEqual(self.client.get(f"/intakes/{pending}/assigned").status_code,302)

    def test_staff_completion_keeps_active_assignee_on_created_repair_and_removes_pending_work(self):
        self.prepare()
        pending=self.intake(owner=self.tech_id)
        picture=io.BytesIO()
        Image.new("RGB",(40,30),"orange").save(picture,"PNG")
        picture.seek(0)
        response=self.post(f"/intakes/{pending}/complete",{"device_type":"phone","brand":"Test",
            "model":"Test Phone","problem":"Broken screen","due":"2030-01-01","location":"A1",
            "acceptance_signature":json.dumps([[[.1,.4],[.2,.3],[.3,.5]]]),
            "photo":(picture,"device.png")},client=self.desk)
        response.request.environ["wsgi.input"].close()
        self.assertEqual(response.status_code,302)
        row=self.row(pending)
        self.assertIsNotNone(row["repair_id"])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT assigned_user_id FROM repairs WHERE id=?",(row["repair_id"],)).fetchone()[0],self.tech_id)
            self.assertEqual(assigned_intakes_for_user(self.tech_id),[])

    def test_inactive_assignee_is_not_shown_as_pending_home_work(self):
        self.prepare()
        self.intake(owner=self.tech_id)
        with self.app.app_context():
            get_db().execute("UPDATE users SET active=0 WHERE id=?",(self.tech_id,))
            get_db().commit()
            self.assertEqual(assigned_intakes_for_user(self.tech_id),[])
        page=self.desk.get("/intakes").get_data(as_text=True)
        self.assertIn("Inactif",page)

    def test_backup_retains_same_workshop_assignment_and_drops_foreign_missing_or_legacy(self):
        self.prepare()
        pending=self.intake(owner=self.tech_id)
        with self.app.app_context():
            original=export_data()
            restore_data(copy.deepcopy(original))
            self.assertEqual(get_db().execute("SELECT assigned_user_id FROM intakes WHERE id=?",(pending,)).fetchone()[0],self.tech_id)
            for mode in ("foreign","missing","legacy"):
                payload=copy.deepcopy(original)
                if mode=="foreign":
                    payload["workshop_id"]="a"*32 if payload["workshop_id"]!="a"*32 else "b"*32
                elif mode=="missing":
                    payload["tables"]["intakes"][0]["assigned_user_id"]=999
                else:
                    payload["tables"]["intakes"][0].pop("assigned_user_id")
                restore_data(payload)
                self.assertIsNone(get_db().execute("SELECT assigned_user_id FROM intakes WHERE id=?",(pending,)).fetchone()[0],mode)


if __name__=="__main__":
    unittest.main()
