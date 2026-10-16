"""The compact repair list uses the same amounts and payment rules as a dossier."""
import unittest
from flask import template_rendered

from montek.db import get_db
from montek.services import create_repair
from tests import test_auth_v012 as accounts


class RepairListV025Tests(unittest.TestCase):
    setUp = accounts.AccountTests.setUp
    tearDown = accounts.AccountTests.tearDown
    post = accounts.AccountTests.post
    bootstrap = accounts.AccountTests.bootstrap
    create_member = accounts.AccountTests.create_member
    member = accounts.AccountTests.member
    user = accounts.AccountTests.user
    login = accounts.AccountTests.login

    def repair(self, **values):
        with self.app.app_context():
            repair_id = create_repair({"client": "Clement Yohan", "contact": "5145550107",
                "brand": "Lenovo", "model": "ThinkPad black", "device_type": "laptop",
                "problem": "Water damage; preserve the important data.", "accessories": "",
                "location": "Atelier B3", "due": "2026-10-20"})
            if values:
                get_db().execute("UPDATE repairs SET " + ",".join(key + "=?" for key in values) + " WHERE id=?",
                                 (*values.values(), repair_id))
                get_db().commit()
        return repair_id

    def capture(self, path="/repairs", client=None):
        contexts = []
        def receive(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(receive, self.app):
            response = (client or self.client).get(path)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True), contexts[-1]

    def add_quote(self, repair_id):
        with self.app.app_context():
            get_db().execute("""INSERT INTO quote_items(repair_id,label,part,shipping,labor,other,credit)
                VALUES(?, 'Screen and labour',10000,100,2500,300,100)""", (repair_id,))
            get_db().commit()

    def test_groups_show_customer_device_problem_owner_location_and_working_status_control(self):
        self.bootstrap()
        repair_id = self.repair(assigned_user_id=self.user("admin")["id"], external_ref="MONT-0107")
        html, context = self.capture()
        row = context["active_repairs"][0]
        self.assertEqual(row["id"], repair_id)
        self.assertEqual(row["assigned_name"], "Alex Admin")
        for visible in ("Clement Yohan", "5145550107", "Lenovo ThinkPad black", "Portable",
                        "Water damage; preserve the important data.", "Atelier B3", "MONT-0107", "Alex Admin"):
            self.assertIn(visible, html)
        self.assertIn(f'action="/repairs/{repair_id}/status"', html)
        self.assertIn('name="expected_status" value="À diagnostiquer"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertIn(f'href="/repairs/{repair_id}#repair-billing"', html)
        self.assertNotIn(f'action="/repairs/{repair_id}/billing"', html)

    def test_final_then_manual_then_taxed_quote_fallback_and_unknown_amount(self):
        self.bootstrap()
        final_id = self.repair(final_price=19000, estimated_price=15000)
        manual_id = self.repair(estimated_price=12345)
        calculated_id = self.repair()
        empty_id = self.repair()
        zero_final_id = self.repair(final_price=0, estimated_price=15000)
        zero_estimate_id = self.repair(estimated_price=0)
        for repair_id in (final_id, manual_id, calculated_id, zero_final_id, zero_estimate_id):
            self.add_quote(repair_id)
        _, context = self.capture()
        rows = {r["id"]: r for r in context["active_repairs"]}
        self.assertEqual(rows[final_id]["list_amount"], 19000)
        self.assertTrue(rows[final_id]["list_amount_is_final"])
        self.assertEqual(rows[manual_id]["list_amount"], 12345)
        self.assertEqual(rows[calculated_id]["list_amount"], 14717)
        self.assertFalse(rows[calculated_id]["list_amount_is_final"])
        self.assertIsNone(rows[empty_id]["list_amount"])
        self.assertEqual(rows[zero_final_id]["list_amount"], 0)
        self.assertEqual(rows[zero_estimate_id]["list_amount"], 0)

    def test_payment_indicator_requires_amount_match_and_diagnostic_remains_separate(self):
        self.bootstrap()
        paid_id = self.repair(final_price=10000, repair_paid=1, repair_paid_amount=10000, diagnostic_paid=0)
        stale_id = self.repair(estimated_price=12000, repair_paid=1, repair_paid_amount=10000, diagnostic_paid=1)
        missing_id = self.repair(repair_paid=1, repair_paid_amount=0)
        _, context = self.capture()
        rows = {r["id"]: r for r in context["active_repairs"]}
        self.assertTrue(rows[paid_id]["list_paid"])
        self.assertFalse(rows[stale_id]["list_paid"])
        self.assertFalse(rows[missing_id]["list_paid"])
        self.assertFalse(rows[paid_id]["diagnostic_paid"])
        self.assertTrue(rows[stale_id]["diagnostic_paid"])

    def test_explicit_priority_and_sections_and_filters_stay_separate(self):
        self.bootstrap()
        admin_id = self.user("admin")["id"]
        active_id = self.repair(assigned_user_id=admin_id,priority='urgent')
        completed_task_id = self.repair()
        handed_over_id = self.repair(status="Remis")
        cancelled_id = self.repair(status="Annulé")
        with self.app.app_context():
            for repair_id, done in ((active_id, 0), (completed_task_id, 1)):
                get_db().execute("INSERT INTO tasks(repair_id,title,due,priority,done) VALUES(?, 'Urgent task','2026-10-20','urgent',?)", (repair_id, done))
            get_db().commit()
        _, context = self.capture()
        rows = {r["id"]: r for r in context["active_repairs"]}
        self.assertTrue(rows[active_id]["urgent"])
        self.assertFalse(rows[completed_task_id]["urgent"])
        self.assertEqual([r["id"] for r in context["handed_over_repairs"]], [handed_over_id])
        self.assertEqual([r["id"] for r in context["cancelled_repairs"]], [cancelled_id])
        _, mine = self.capture("/repairs?mine=1")
        self.assertEqual([r["id"] for r in mine["active_repairs"]], [active_id])
        _, contact = self.capture("/repairs?q=5145550107&status=Annul%C3%A9")
        self.assertEqual(contact["active_repairs"], [])
        self.assertEqual([r["id"] for r in contact["cancelled_repairs"]], [cancelled_id])

    def test_technician_sees_read_only_payment_link_and_untrusted_values_are_escaped(self):
        self.bootstrap()
        technician = self.member("list-tech")
        repair_id = self.repair(client='<img src=x onerror="alert(1)">', problem='<script>bad()</script>',
                               estimated_price=2500)
        html, _ = self.capture(client=technician)
        self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', html)
        self.assertNotIn('<script>bad()', html)
        self.assertIn(f'href="/repairs/{repair_id}#repair-billing"', html)
        self.assertNotIn(f'action="/repairs/{repair_id}/billing"', html)
        self.assertEqual(self.post(f"/repairs/{repair_id}/billing", {"repair_paid": "1", "expected_amount": "2500"}, client=technician).status_code, 403)


if __name__ == "__main__":
    unittest.main()
