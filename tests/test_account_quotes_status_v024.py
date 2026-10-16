import copy
import unittest
from flask import template_rendered

from montek.backup import export_data, restore_data
from montek.db import get_db, settings
from montek.services import create_repair
from tests import test_auth_v012 as account_fixture

STAMP = "2026-10-14T10:00:00+00:00"


class AccountQuoteStatusV024Tests(unittest.TestCase):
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
        self.tech = self.member("quote-tech")
        self.other = self.member("quote-other")
        self.tech_id = self.user("quote-tech")["id"]

    def repair(self, model="TEST_DEVICE", status="À diagnostiquer", due="2000-01-01"):
        with self.app.app_context():
            repair_id=create_repair({"client":"Test Customer","contact":"5145550100","model":model,
                "problem":"Screen","accessories":"","location":"A1","due":due})
            get_db().execute("UPDATE repairs SET status=?,assigned_user_id=? WHERE id=?",(status,self.tech_id,repair_id))
            get_db().commit()
            return repair_id

    def row(self, repair_id):
        with self.app.app_context():
            return dict(get_db().execute("SELECT * FROM repairs WHERE id=?",(repair_id,)).fetchone())

    def capture(self, url, client=None):
        captured=[]
        def receive(sender, template, context, **extra):
            captured.append(context)
        with template_rendered.connected_to(receive,self.app):
            response=(client or self.tech).get(url)
        self.assertEqual(response.status_code,200)
        return response,captured[-1]

    def item(self, repair_id, **values):
        return self.post(f"/repairs/{repair_id}/items",{"label":"Screen replacement","part":"20",
            "shipping":"2","other":"0","credit":"0","hours":"1","rate":"30",**values},client=self.tech)

    def test_technician_language_is_private_persistent_and_resists_target_user_forgery(self):
        self.prepare()
        other_before=self.user("quote-other")["ui_language"]
        admin_before=self.user("admin")["ui_language"]
        with self.app.app_context():
            global_before=settings()["ui_language"]
        response=self.post("/account/language",{"ui_language":"en","user_id":str(self.user("quote-other")["id"])},client=self.tech)
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.user("quote-tech")["ui_language"],"en")
        self.assertEqual(self.user("quote-other")["ui_language"],other_before)
        self.assertEqual(self.user("admin")["ui_language"],admin_before)
        with self.app.app_context():
            self.assertEqual(settings()["ui_language"],global_before)
        self.assertIn('<html lang="en"',self.tech.get("/account/password").get_data(as_text=True))
        self.assertEqual(self.post("/account/logout",client=self.tech).status_code,302)
        self.assertEqual(self.login("quote-tech","member-passphrase",self.tech).status_code,302)
        self.assertIn('<html lang="en"',self.tech.get("/").get_data(as_text=True))
        self.assertEqual(self.post("/account/language",{"ui_language":"fr"},client=self.tech).status_code,302)
        self.assertEqual(self.user("quote-tech")["ui_language"],"fr")

    def test_invalid_language_cannot_change_preference_or_global_settings(self):
        self.prepare()
        self.post("/account/language",{"ui_language":"en"},client=self.tech)
        for invalid in ("es","EN","../../fr","fr,en"):
            self.assertEqual(self.post("/account/language",{"ui_language":invalid},client=self.tech).status_code,302)
            self.assertEqual(self.user("quote-tech")["ui_language"],"en")
        with self.app.app_context():
            self.assertEqual(settings()["ui_language"],"fr")
        self.assertEqual(self.post("/account/language",{"ui_language":""},client=self.tech).status_code,302)
        self.assertEqual(self.user("quote-tech")["ui_language"],"")

    def test_customer_session_uses_shop_language_and_cannot_change_account_preference(self):
        self.prepare()
        self.post("/account/language",{"ui_language":"en"})
        self.client.get("/intakes")
        self.assertEqual(self.post("/intake/start",{"kind":"intake"}).status_code,302)
        self.assertIn('<html lang="fr"',self.client.get("/intake").get_data(as_text=True))
        response=self.post("/account/language",{"ui_language":"fr"})
        self.assertEqual(response.status_code,302)
        self.assertEqual(response.location,"/intake")
        self.assertEqual(self.user("admin")["ui_language"],"en")

    def test_technician_can_add_approve_remove_quote_but_not_manage_payments(self):
        self.prepare()
        repair_id=self.repair()
        self.assertEqual(self.item(repair_id).status_code,302)
        with self.app.app_context():
            item_id=get_db().execute("SELECT id FROM quote_items WHERE repair_id=?",(repair_id,)).fetchone()[0]
        self.assertEqual(self.post(f"/repairs/{repair_id}/approve",client=self.tech).status_code,302)
        self.assertEqual(self.row(repair_id)["approved"],1)
        self.assertEqual(self.post(f"/repairs/{repair_id}/items/{item_id}/remove",client=self.tech).status_code,302)
        self.assertEqual(self.row(repair_id)["approved"],0)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM quote_items WHERE repair_id=?",(repair_id,)).fetchone()[0],0)
        before=self.row(repair_id)
        self.assertEqual(self.post(f"/repairs/{repair_id}/billing",{"diagnostic_paid":"1","repair_paid":"1","estimated_price":"1","expected_amount":""},client=self.tech).status_code,403)
        self.assertEqual(self.row(repair_id),before)

    def test_manual_estimate_requires_current_value_and_never_accepts_payment_or_final_price_fields(self):
        self.prepare()
        repair_id=self.repair()
        self.assertEqual(self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"123.45","expected_estimate":""},client=self.tech).status_code,302)
        self.assertEqual(self.row(repair_id)["estimated_price"],12345)
        before=self.row(repair_id)
        self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"200","expected_estimate":""},client=self.tech)
        self.assertEqual(self.row(repair_id),before)
        for protected in ("final_price","diagnostic_paid","repair_paid"):
            self.assertEqual(self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"200","expected_estimate":"12345",protected:"1"},client=self.tech).status_code,403,protected)
            self.assertEqual(self.row(repair_id),before)
        for invalid in ("-1","NaN","Infinity","1000001"):
            self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":invalid,"expected_estimate":"12345"},client=self.tech)
            self.assertEqual(self.row(repair_id),before)
        self.assertEqual(self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"","expected_estimate":"12345"},client=self.tech).status_code,302)
        self.assertIsNone(self.row(repair_id)["estimated_price"])

    def test_quote_item_remove_and_approve_reject_forged_payment_and_final_price_fields(self):
        self.prepare()
        repair_id=self.repair()
        self.assertEqual(self.item(repair_id).status_code,302)
        with self.app.app_context():
            item_id=get_db().execute("SELECT id FROM quote_items WHERE repair_id=?",(repair_id,)).fetchone()[0]
            get_db().execute("""UPDATE repairs SET status='Prêt',estimated_price=10000,final_price=10000,
                diagnostic_paid=1,diagnostic_paid_at=?,repair_paid=1,repair_paid_at=?,repair_paid_amount=10000 WHERE id=?""",(STAMP,STAMP,repair_id))
            get_db().commit()
        before=self.row(repair_id)
        for protected in ("final_price","diagnostic_paid","repair_paid"):
            for suffix in ("items","approve",f"items/{item_id}/remove"):
                response=self.post(f"/repairs/{repair_id}/{suffix}",{"label":"FORGED_PRICE_CHANGE","part":"1",protected:"1"},client=self.tech)
                self.assertEqual(response.status_code,403,(suffix,protected))
                self.assertEqual(self.row(repair_id),before,(suffix,protected))
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM quote_items WHERE repair_id=?",(repair_id,)).fetchone()[0],1)

    def test_estimate_only_invalidates_repair_payment_when_payable_amount_changes(self):
        self.prepare()
        repair_id=self.repair()
        with self.app.app_context():
            get_db().execute("""UPDATE repairs SET estimated_price=10000,diagnostic_paid=1,diagnostic_paid_at=?,
                repair_paid=1,repair_paid_at=?,repair_paid_amount=10000 WHERE id=?""",(STAMP,STAMP,repair_id))
            get_db().commit()
        self.assertEqual(self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"100.00","expected_estimate":"10000"},client=self.tech).status_code,302)
        same=self.row(repair_id)
        self.assertEqual((same["repair_paid"],same["repair_paid_at"],same["repair_paid_amount"]),(1,STAMP,10000))
        self.assertEqual(self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"125","expected_estimate":"10000"},client=self.tech).status_code,302)
        changed=self.row(repair_id)
        self.assertEqual((changed["repair_paid"],changed["repair_paid_at"],changed["repair_paid_amount"]),(0,"",None))
        self.assertEqual((changed["diagnostic_paid"],changed["diagnostic_paid_at"]),(1,STAMP))
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET final_price=15000,repair_paid=1,repair_paid_at=?,repair_paid_amount=15000 WHERE id=?",(STAMP,repair_id))
            get_db().commit()
        self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"200","expected_estimate":"12500"},client=self.tech)
        fixed=self.row(repair_id)
        self.assertEqual((fixed["repair_paid"],fixed["repair_paid_amount"],fixed["final_price"]),(1,15000,15000))

    def test_closed_cancelled_and_handed_over_repairs_reject_all_quote_mutations(self):
        self.prepare()
        for status in ("Annulé","Remis"):
            repair_id=self.repair()
            self.assertEqual(self.item(repair_id).status_code,302)
            with self.app.app_context():
                item_id=get_db().execute("SELECT id FROM quote_items WHERE repair_id=?",(repair_id,)).fetchone()[0]
                get_db().execute("UPDATE repairs SET status=?,final_price=10000 WHERE id=?",(status,repair_id))
                get_db().commit()
            before=self.row(repair_id)
            self.item(repair_id,label="FORBIDDEN_CLOSED_ITEM")
            self.post(f"/repairs/{repair_id}/estimate",{"estimated_price":"1","expected_estimate":""},client=self.tech)
            self.post(f"/repairs/{repair_id}/approve",client=self.tech)
            self.post(f"/repairs/{repair_id}/items/{item_id}/remove",client=self.tech)
            self.assertEqual(self.row(repair_id),before,status)
            with self.app.app_context():
                self.assertEqual(get_db().execute("SELECT id FROM quote_items WHERE repair_id=?",(repair_id,)).fetchall()[0][0],item_id)

    def test_cancelled_repairs_are_excluded_from_active_attention_late_calendar_and_home_counts(self):
        self.prepare()
        active=self.repair("ACTIVE_DEVICE",due="2000-01-01")
        cancelled=self.repair("CANCELLED_DEVICE",status="Annulé",due="2000-01-01")
        handed=self.repair("HANDED_DEVICE",status="Remis",due="2000-01-01")
        with self.app.app_context():
            for repair_id in (active,cancelled,handed):
                get_db().execute("INSERT INTO tasks(title,repair_id,due,priority) VALUES('Urgent',?,'2000-01-01','urgent')",(repair_id,))
            get_db().commit()
        for query in ("active=1","attention=1","late=1","due=2000-01-01"):
            _,context=self.capture("/repairs?"+query)
            self.assertEqual([row["id"] for row in context["active_repairs"]],[active],query)
            self.assertEqual(context["cancelled_repairs"],[],query)
            self.assertEqual(context["handed_over_repairs"],[],query)
        _,home=self.capture("/")
        self.assertEqual((home["active"],home["mine_count"],home["urgent"],home["ready"]),(1,1,1,0))
        _,calendar=self.capture("/calendar?month=2000-01")
        self.assertEqual(calendar["month_total"],1)
        page,filtered=self.capture("/repairs?status=Annul%C3%A9")
        self.assertEqual([row["id"] for row in filtered["cancelled_repairs"]],[cancelled])
        self.assertIn('<option value="Annulé" selected>',page.get_data(as_text=True))

    def test_cancelled_status_roundtrips_backup_without_reopening_repair(self):
        self.prepare()
        repair_id=self.repair(status="Annulé")
        with self.app.app_context():
            original=export_data()
            self.assertEqual(original["tables"]["repairs"][0]["status"],"Annulé")
            restore_data(copy.deepcopy(original))
            restored=get_db().execute("SELECT status FROM repairs WHERE id=?",(repair_id,)).fetchone()[0]
            self.assertEqual(restored,"Annulé")


if __name__=="__main__":
    unittest.main()
