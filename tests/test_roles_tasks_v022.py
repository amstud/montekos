import sqlite3
import unittest
import json
from pathlib import Path
from unittest.mock import patch
from flask import template_rendered
from tests import test_auth_v012 as account_fixture
from montek.auth import init_auth_schema
from montek.daily import daily_summary
from montek.daily import init_daily_schema
from montek.db import get_db
from montek.people import init_task_schema


class RolesAndAssignmentsTests(unittest.TestCase):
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
        self.tech = self.member("tech")
        self.other = self.member("other")
        self.desk = self.member("desk", "front_desk")
        self.manager = self.member("manager", "manager")
        self.tech_id = self.user("tech")["id"]
        self.other_id = self.user("other")["id"]

    def edit_values(self, account_name, **changes):
        user = self.user(account_name)
        return {"name": user["name"], "username": user["username"], "email": user["email"], "role": user["role"], "active": str(user["active"]), **changes}

    def context(self, client, url):
        captured = []
        def record(sender, template, context, **extra):
            captured.append(context)
        with template_rendered.connected_to(record, self.app):
            response = client.get(url)
        self.assertEqual(response.status_code, 200)
        return captured[-1]

    def task(self, title, assignees):
        response = self.post("/tasks", {"title": title, "due": "2020-01-01", "priority": "normal", "owner_user_ids_configured": "1", "owner_user_ids": [str(uid) for uid in assignees]}, client=self.desk)
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            return get_db().execute("SELECT max(id) FROM tasks").fetchone()[0]

    def daily(self, title, assignees):
        response = self.post("/daily/new", {"title": title, "assigned_user_ids_configured": "1", "assigned_user_ids": [str(uid) for uid in assignees]}, client=self.desk)
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            return get_db().execute("SELECT max(id) FROM daily_templates").fetchone()[0]

    def test_four_roles_and_manager_cannot_touch_admin_or_grant_admin(self):
        self.prepare()
        admin_id = self.user("admin")["id"]
        original = self.user("admin")
        for changes in ({"name": "Changed"}, {"active": "0"}, {"role": "technician"}, {"password": "reset-password-long"}):
            self.assertEqual(self.post(f"/accounts/{admin_id}/edit", self.edit_values("admin", **changes), client=self.manager).status_code, 403)
        self.assertEqual(self.user("admin"), original)
        self.assertEqual(self.post("/accounts", {"name": "Bad", "username": "bad", "email": "bad@example.test", "role": "admin", "password": "reset-password-long"}, client=self.manager).status_code, 403)
        tech_id = self.tech_id
        self.assertEqual(self.post(f"/accounts/{tech_id}/edit", self.edit_values("tech", role="admin"), client=self.manager).status_code, 403)
        self.assertEqual(self.post(f"/accounts/{tech_id}/edit", self.edit_values("tech", role="manager"), client=self.manager).status_code, 302)
        self.assertEqual(self.user("tech")["role"], "manager")
        page = self.manager.get("/accounts").get_data(as_text=True)
        self.assertNotIn(f'action="/accounts/{admin_id}/edit"', page)
        self.assertNotIn('href="/accounts/mail"', page)

    def test_front_desk_operational_access_and_technician_restrictions(self):
        self.prepare()
        for path in ("/prices/scan", "/tasks", "/daily", "/clients", "/settings", "/reports"):
            self.assertEqual(self.desk.get(path).status_code, 200, path)
        for path in ("/accounts", "/database", "/square", "/accounts/mail"):
            self.assertEqual(self.desk.get(path).status_code, 403, path)
        for path in ("/prices/scan", "/reports", "/intake", "/repairs/new", "/square"):
            self.assertEqual(self.tech.get(path).status_code, 403, path)
        for path in ("/tasks", "/daily", "/repairs"):
            self.assertEqual(self.tech.get(path).status_code, 200, path)

    def test_multi_assignment_homepage_only_mine_team_tab_all(self):
        self.prepare()
        mine = self.task("MY_TASK_V022", [self.tech_id, self.other_id])
        self.task("OTHER_TASK_V022", [self.other_id])
        self.task("UNASSIGNED_TASK_V022", [])
        own = self.tech.get("/").get_data(as_text=True)
        self.assertIn("MY_TASK_V022", own)
        self.assertNotIn("OTHER_TASK_V022", own)
        self.assertNotIn("UNASSIGNED_TASK_V022", own)
        admin = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("MY_TASK_V022", admin)
        team = self.tech.get("/tasks").get_data(as_text=True)
        for title in ("MY_TASK_V022", "OTHER_TASK_V022", "UNASSIGNED_TASK_V022"):
            self.assertIn(title, team)
        self.assertIn("Member tech", team)
        self.assertIn("Member other", team)
        self.assertEqual(self.post(f"/tasks/{mine}/edit", {"title": "Renamed", "due": "2026-10-20"}, client=self.tech).status_code, 302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM task_assignees WHERE task_id=?", (mine,)).fetchone()[0], 2)
            record = get_db().execute("SELECT * FROM tasks WHERE id=?", (mine,)).fetchone()
            self.assertEqual(record["created_by"], "Member desk")
            self.assertEqual(record["creator_user_id"], self.user("desk")["id"])

    def test_multi_daily_home_own_team_page_all_and_shared_completion(self):
        self.prepare()
        mine = self.daily("MY_DAILY_V022", [self.tech_id, self.other_id])
        other = self.daily("OTHER_DAILY_V022", [self.other_id])
        self.daily("UNASSIGNED_DAILY_V022", [])
        with patch("montek.daily.workshop_day", return_value="2026-10-13"):
            home = self.context(self.tech, "/")
            self.assertEqual([task["id"] for task in home["daily_summary"]["items"]], [mine])
            admin_home = self.context(self.client, "/")
            self.assertEqual(admin_home["daily_summary"]["items"], [])
            team = self.context(self.tech, "/daily")
            self.assertEqual(team["daily"]["total"], 3)
            for client in (self.tech, self.other):
                self.assertEqual(self.post(f"/daily/{mine}/check", {"done": "1", "work_date": "2026-10-13"}, client=client).status_code, 302)
            self.assertEqual(self.post(f"/daily/{other}/check", {"done": "1", "work_date": "2026-10-13"}, client=self.tech).status_code, 403)
            with self.app.app_context():
                self.assertEqual(get_db().execute("SELECT count(*) FROM daily_completions").fetchone()[0], 1)

    def test_invalid_duplicate_inactive_and_spoofed_assignees(self):
        self.prepare()
        for values in ([str(self.tech_id), str(self.tech_id)], [str(self.tech_id), "0"+str(self.tech_id)], ["99999"], ["-1"], ["x"]):
            self.post("/tasks", {"title": "Rejected", "due": "2026-10-13", "priority": "normal", "owner_user_ids": values}, client=self.desk)
            self.post("/daily/new", {"title": "Rejected", "assigned_user_ids": values}, client=self.desk)
        self.assertEqual(self.post("/tasks", {"title": "Spoof", "due": "2026-10-13", "priority": "normal", "owner_user_ids": [str(self.other_id)]}, client=self.tech).status_code, 403)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            self.assertEqual(get_db().execute("SELECT count(*) FROM daily_templates").fetchone()[0], 0)

    def test_removed_team_messaging_routes_are_unavailable_and_do_not_write(self):
        self.prepare()
        with self.app.app_context():
            before = [get_db().execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                      for table in ("team_messages", "team_message_recipients")]
        for client in (self.client, self.tech, self.desk, self.manager):
            self.assertEqual(client.get("/team/messages").status_code, 404)
            self.assertEqual(self.post("/team/messages", {"body": "SHOULD_NOT_BE_CREATED", "recipients": [str(self.other_id)]}, client=client).status_code, 404)
            self.assertEqual(self.post("/team/messages/1/read", client=client).status_code, 404)
            for path in ("/", "/tools"):
                page = client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertNotIn('href="/team/messages"', page.get_data(as_text=True))
        with self.app.app_context():
            after = [get_db().execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("team_messages", "team_message_recipients")]
            self.assertEqual(after, before, "Removed messaging URLs cannot mutate retained historical tables")

    def test_technician_can_work_repair_but_not_change_client_price_or_payment(self):
        self.prepare()
        with self.app.app_context():
            connection=get_db()
            client_id=connection.execute("INSERT INTO clients(name) VALUES('Client')").lastrowid
            repair_id=connection.execute("INSERT INTO repairs(client_id,client,model,problem,due,created_at) VALUES(?,'Client','Tablet','Screen','2026-10-20','2026-10-13')",(client_id,)).lastrowid
            connection.commit()
        for suffix in ("update","price","billing","signatures","delete"):
            self.assertEqual(self.post(f"/repairs/{repair_id}/{suffix}",{},client=self.tech).status_code,403,suffix)
        self.assertEqual(self.post(f"/repairs/{repair_id}/status",{"status":"En réparation","expected_status":"À diagnostiquer"},client=self.tech).status_code,302)
        self.assertEqual(self.post(f"/repairs/{repair_id}/location",{"location":"Étagère B","expected_location":"Réception"},client=self.tech).status_code,302)
        self.assertEqual(self.post(f"/repairs/{repair_id}/diagnosis",{"diagnosis":"Écran à remplacer"},client=self.tech).status_code,302)
        with self.app.app_context():
            row=get_db().execute("SELECT * FROM repairs WHERE id=?",(repair_id,)).fetchone()
            self.assertEqual((row["client"],row["status"],row["location"],row["diagnosis"]),("Client","En réparation","Étagère B","Écran à remplacer"))

    def test_single_assignee_migration_is_idempotent_and_preserves_daily_history(self):
        self.prepare()
        with self.app.app_context():
            connection=get_db()
            task=connection.execute("INSERT INTO tasks(title,due,owner_user_id) VALUES('Legacy task','2026-10-13',?)",(self.tech_id,)).lastrowid
            daily=connection.execute("INSERT INTO daily_templates(title,assigned_user_id,created_at,updated_at) VALUES('Legacy recurring',?,'2026-10-13','2026-10-13')",(self.other_id,)).lastrowid
            connection.execute("INSERT INTO daily_completions VALUES(?,'2026-10-13',?,'2026-10-13')",(daily,self.tech_id))
            connection.execute("DELETE FROM auth_meta WHERE key IN ('task_assignees_v022','daily_assignees_v022')")
            connection.commit()
            for _ in range(2):
                init_task_schema(connection)
                init_daily_schema(connection)
            self.assertEqual(tuple(connection.execute("SELECT task_id,user_id FROM task_assignees").fetchone()),(task,self.tech_id))
            self.assertEqual(tuple(connection.execute("SELECT template_id,user_id FROM daily_assignees").fetchone()),(daily,self.other_id))
            self.assertEqual(connection.execute("SELECT count(*) FROM daily_completions").fetchone()[0],1)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_technician_status_route_cannot_bypass_final_price_permissions(self):
        self.prepare()
        self.assertEqual(self.post("/repairs/new",{"client":"Price Client","model":"Tablet","problem":"Screen","location":"A1","due":"2030-01-01"}).status_code,302)
        path="/repairs/1/status"
        self.assertEqual(self.post(path,{"status":"Prêt","expected_status":"À diagnostiquer","final_price":"100"}).status_code,302)
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET repair_paid=1,repair_paid_amount=10000,repair_paid_at='2026-10-14T12:00:00' WHERE id=1")
            get_db().commit()
        self.assertEqual(self.post(path,{"status":"En réparation","expected_status":"Prêt"},client=self.tech).status_code,302)
        with self.app.app_context():
            before=dict(get_db().execute("SELECT * FROM repairs WHERE id=1").fetchone())
            event_count=get_db().execute("SELECT count(*) FROM events").fetchone()[0]
        for target in ("En réparation","Prêt","Remis"):
            self.assertEqual(self.post(path,{"status":target,"expected_status":"En réparation","final_price":"1","confirm_handover":"yes"},client=self.tech).status_code,403)
        with self.app.app_context():
            self.assertEqual(dict(get_db().execute("SELECT * FROM repairs WHERE id=1").fetchone()),before)
            self.assertEqual(get_db().execute("SELECT count(*) FROM events").fetchone()[0],event_count)
        self.assertEqual(self.post(path,{"status":"Prêt","expected_status":"En réparation","final_price":"100"},client=self.tech).status_code,302)
        self.assertEqual(self.post(path,{"status":"Remis","expected_status":"Prêt","confirm_handover":"yes"},client=self.tech).status_code,302)
        self.assertEqual(self.post(path,{"status":"Remis","expected_status":"Remis","final_price":"1","confirm_handover":"yes"},client=self.tech).status_code,403)
        with self.app.app_context():
            row=get_db().execute("SELECT * FROM repairs WHERE id=1").fetchone()
            self.assertEqual((row["status"],row["final_price"],row["repair_paid"],row["repair_paid_amount"]),("Remis",10000,1,10000))

    def test_technician_missing_price_status_form_is_readonly(self):
        self.prepare()
        self.assertEqual(self.post("/repairs/new",{"client":"No Price","model":"Tablet","problem":"Screen","location":"A1","due":"2030-01-01"}).status_code,302)
        path="/repairs/1/status"
        response=self.post(path,{"status":"Prêt","expected_status":"À diagnostiquer"},client=self.tech)
        self.assertEqual(response.status_code,422)
        html=response.get_data(as_text=True)
        self.assertNotIn('name="final_price"',html)
        self.assertIn("Demandez à l’accueil",html)
        self.assertIn('class="button primary" disabled',html)
        self.assertEqual(self.post(path,{"status":"Prêt","expected_status":"À diagnostiquer","final_price":"100"},client=self.tech).status_code,403)
        with self.app.app_context():
            self.assertIsNone(get_db().execute("SELECT final_price FROM repairs WHERE id=1").fetchone()[0])

    def test_technician_can_capture_exit_but_cannot_change_acceptance_signature(self):
        self.prepare()
        acceptance=json.dumps([[[.1,.2],[.2,.4],[.5,.3],[.8,.5]]])
        exit_signature=json.dumps([[[.1,.7],[.3,.2],[.6,.5],[.9,.3]]])
        with self.app.app_context():
            connection=get_db()
            client_id=connection.execute("INSERT INTO clients(name) VALUES('Signature Client')").lastrowid
            repair_id=connection.execute("INSERT INTO repairs(client_id,client,model,problem,due,created_at,acceptance_signature,acceptance_signed_at) VALUES(?,'Signature Client','Tablet','Screen','2026-10-20','2026-10-13',?,'2026-10-13T12:00:00')",(client_id,acceptance)).lastrowid
            connection.commit()
        path=f"/repairs/{repair_id}/signatures"
        html=self.tech.get(path).get_data(as_text=True)
        self.assertNotIn('name="kind" value="acceptance"',html)
        self.assertIn('name="kind" value="exit"',html)
        self.assertEqual(self.post(path,{"kind":"acceptance","signature":exit_signature},client=self.tech).status_code,403)
        self.assertEqual(self.post(path,{"kind":"exit","signature":exit_signature,"acceptance_signature":exit_signature},client=self.tech).status_code,403)
        self.assertEqual(self.post(path,{"kind":"exit","signature":exit_signature},client=self.tech).status_code,302)
        with self.app.app_context():
            row=get_db().execute("SELECT * FROM repairs WHERE id=?",(repair_id,)).fetchone()
            self.assertEqual(row["acceptance_signature"],acceptance)
            self.assertEqual(json.loads(row["exit_signature"]),json.loads(exit_signature))


class MigrationV022Tests(unittest.TestCase):
    def test_role_constraint_migrates_preserving_ids_sessions_hashes_and_foreign_keys(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("PRAGMA foreign_keys=ON")
        schema = Path("montek/auth_schema.sql").read_text(encoding="utf-8").replace("'admin','manager','front_desk','technician'", "'admin','manager','technician'")
        conn.executescript(schema)
        conn.execute("INSERT INTO users VALUES(14,'Manager','manager','m@example.test','hash','manager',1,9,'a','b')")
        conn.execute("CREATE TABLE child(id INTEGER PRIMARY KEY,user_id REFERENCES users(id))")
        conn.execute("INSERT INTO child VALUES(1,14)")
        conn.execute("INSERT INTO password_reset_tokens VALUES('digest',14,99999,NULL,1)")
        conn.commit()
        init_auth_schema(conn)
        init_auth_schema(conn)
        self.assertEqual(conn.execute("SELECT id,role,password_hash,auth_version FROM users").fetchone(), (14, "manager", "hash", 9))
        self.assertEqual(conn.execute("SELECT user_id FROM child").fetchone()[0], 14)
        self.assertEqual(conn.execute("SELECT user_id FROM password_reset_tokens").fetchone()[0], 14)
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        conn.execute("UPDATE users SET role='front_desk' WHERE id=14")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE users SET role='invalid' WHERE id=14")
        conn.close()


if __name__ == "__main__":
    unittest.main()
