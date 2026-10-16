"""Repair completion and confirmed changes to an already-ready total."""
import copy
import json
import unittest
from html.parser import HTMLParser
from unittest.mock import patch

from flask import template_rendered

from tests import test_auth_v012
from montek.backup import export_data, restore_data
from montek.db import get_db
from montek.services import STATUSES, create_repair, one, pickup_history


SIGNATURE = json.dumps([[[0.1, 0.4], [0.2, 0.3], [0.3, 0.5], [0.5, 0.2]]])
COMPLETED = "Réparation terminée"


class Inputs(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        if tag == "input":
            fields = dict(attributes)
            if "name" in fields:
                self.values[fields["name"]] = fields


class RepairsV017Tests(unittest.TestCase):
    def setUp(self):
        self.accounts = test_auth_v012.AccountTests()
        self.accounts.setUp()
        self.accounts.bootstrap()
        self.app = self.accounts.app
        self.client = self.accounts.client
        with self.app.app_context():
            self.repair_id = create_repair({"client": "Jamie", "contact": "jamie@example.test",
                "model": "Ready test device", "problem": "Écran", "accessories": "Chargeur",
                "location": "Atelier", "due": "2030-01-01", "acceptance_signature": SIGNATURE})
        self.price_path = f"/repairs/{self.repair_id}/price"
        self.status_path = f"/repairs/{self.repair_id}/status"

    def tearDown(self):
        self.accounts.tearDown()

    def post(self, path, values=None, client=None):
        return self.accounts.post(path, values, client)

    def repair(self):
        with self.app.app_context():
            return dict(one("repairs", self.repair_id))

    def events(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute(
                "SELECT * FROM events WHERE repair_id=? ORDER BY id", (self.repair_id,))]

    def contacts(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute(
                "SELECT * FROM pickup_contacts WHERE repair_id=? ORDER BY id", (self.repair_id,))]

    def ready(self):
        with self.app.app_context():
            db = get_db()
            db.execute("""UPDATE repairs SET status='Prêt', final_price=14900,
                ready_at='2026-01-01T08:00:00-05:00',exit_signature=?,
                exit_signed_at='2026-01-01T08:05:00-05:00',handover_override='old override' WHERE id=?""",
                (SIGNATURE, self.repair_id))
            db.commit()

    def price(self, **changes):
        return {"expected_status": "Prêt", "expected_price": "14900", "final_price": "175.49",
                "confirm_price": "yes", **changes}

    def test_completed_precedes_ready_and_does_not_require_a_quote_or_final_price(self):
        self.assertEqual(STATUSES[STATUSES.index("Prêt") - 1], COMPLETED)
        response = self.post(self.status_path, {"status": COMPLETED, "expected_status": "À diagnostiquer"})
        self.assertEqual(response.status_code, 302)
        completed = self.repair()
        self.assertEqual(completed["status"], COMPLETED)
        self.assertIsNone(completed["final_price"])
        self.assertEqual(completed["ready_at"], "")
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM quote_items").fetchone()[0], 0)
        self.assertEqual(self.post(self.status_path, {"status": "Prêt", "expected_status": COMPLETED}).status_code, 422)
        self.assertEqual(self.repair()["status"], COMPLETED)
        self.assertEqual(self.post(self.status_path, {"status": "Prêt", "expected_status": COMPLETED,
            "final_price": "25.75"}).status_code, 302)
        self.assertEqual((self.repair()["status"], self.repair()["final_price"]), ("Prêt", 2575))
        self.assertTrue(self.repair()["ready_at"])

    def test_completed_is_filterable_and_visible_in_french_and_english(self):
        self.post(self.status_path, {"status": COMPLETED, "expected_status": "À diagnostiquer"})
        with self.app.app_context():
            other = create_repair({"client": "Sam", "contact": "", "model": "Another test device",
                "problem": "Charge", "accessories": "", "location": "Atelier", "due": "2030-01-01"})
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        template_rendered.connect(capture, self.app)
        try:
            response = self.client.get("/repairs", query_string={"status": COMPLETED})
        finally:
            template_rendered.disconnect(capture, self.app)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in contexts[-1]["active_repairs"]], [self.repair_id])
        self.assertNotEqual(other, self.repair_id)
        html = response.get_data(as_text=True)
        self.assertIn(COMPLETED, html)
        self.assertLess(html.index(f'value="{COMPLETED}"'), html.index('value="Prêt"'))
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        for path in (f"/repairs/{self.repair_id}", "/repairs"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Repair completed", response.get_data(as_text=True))

    def test_completed_status_survives_backup_and_invalid_status_restore_is_atomic(self):
        self.post(self.status_path, {"status": COMPLETED, "expected_status": "À diagnostiquer"})
        with self.app.app_context():
            payload = export_data()
            restore_data(copy.deepcopy(payload))
            restored = one("repairs", self.repair_id)
            self.assertEqual((restored["status"], restored["final_price"], restored["ready_at"]), (COMPLETED, None, ""))
            invalid = copy.deepcopy(payload)
            invalid["tables"]["repairs"][0]["status"] = "Invented status"
            with self.assertRaises(ValueError):
                restore_data(invalid)
            self.assertEqual(one("repairs", self.repair_id)["status"], COMPLETED)

    def test_ready_price_page_has_current_amount_snapshot_and_explicit_confirmation(self):
        self.ready()
        response = self.client.get(self.price_path)
        self.assertEqual(response.status_code, 200)
        inputs = Inputs(response.get_data(as_text=True)).values
        self.assertEqual(inputs["final_price"]["value"], "149.00")
        self.assertEqual(inputs["expected_price"]["value"], "14900")
        self.assertEqual(inputs["expected_status"]["value"], "Prêt")
        self.assertEqual((inputs["confirm_price"]["type"], inputs["confirm_price"]["value"]), ("checkbox", "yes"))
        self.assertIn("csrf_token", inputs)
        self.assertIn(self.price_path, self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True))

    def test_confirmed_ready_price_keeps_ready_cycle_contacts_and_acceptance_and_logs_amounts_actor(self):
        self.ready()
        self.assertEqual(self.post(f"/repairs/{self.repair_id}/pickup-contact",
            {"kind": "call_out", "outcome": "answered", "notes": "Vient demain"}).status_code, 302)
        before, contacts, events = self.repair(), self.contacts(), self.events()
        response = self.post(self.price_path, self.price())
        self.assertEqual(response.status_code, 302)
        after = self.repair()
        self.assertEqual((after["status"], after["final_price"]), ("Prêt", 17549))
        for name in ("ready_at", "handed_over_at", "acceptance_signature", "acceptance_signed_at"):
            self.assertEqual(after[name], before[name], name)
        self.assertEqual((after["exit_signature"], after["exit_signed_at"], after["handover_override"]), ("", "", ""))
        self.assertEqual(self.contacts(), contacts)
        with self.app.app_context():
            self.assertTrue(pickup_history(one("repairs", self.repair_id))[1]["notified"])
        new_events = self.events()[len(events):]
        self.assertEqual(len(new_events), 1)
        for value in ("149,00", "175,49", "Alex Admin"):
            self.assertIn(value, new_events[0]["description"])
        html = self.client.get(f"/repairs/{self.repair_id}").get_data(as_text=True)
        self.assertIn("175,49 $", html)
        self.assertIn("Vient demain", html)

    def test_missing_confirmation_keeps_entered_amount_and_does_not_change_the_record(self):
        self.ready()
        before, events = self.repair(), self.events()
        response = self.post(self.price_path, self.price(confirm_price=""))
        self.assertEqual(response.status_code, 422)
        html = response.get_data(as_text=True)
        self.assertIn('role="alert"', html)
        self.assertEqual(Inputs(html).values["final_price"]["value"], "175.49")
        self.assertEqual(self.repair(), before)
        self.assertEqual(self.events(), events)

    def test_invalid_ready_price_never_modifies_record_or_history(self):
        self.ready()
        before, events = self.repair(), self.events()
        for invalid in ("", "-1", "NaN", "Infinity", "1000000.01", "abc"):
            with self.subTest(price=invalid):
                response = self.post(self.price_path, self.price(final_price=invalid))
                self.assertEqual(response.status_code, 422)
                self.assertIn('role="alert"', response.get_data(as_text=True))
                self.assertEqual(self.repair(), before)
                self.assertEqual(self.events(), events)

    def test_zero_price_is_valid_and_never_has_taxes_added_again(self):
        self.ready()
        self.assertEqual(self.post(self.price_path, self.price(final_price="0.00")).status_code, 302)
        self.assertEqual((self.repair()["status"], self.repair()["final_price"]), ("Prêt", 0))

    def test_noop_price_does_not_require_confirmation_or_revoke_signature(self):
        self.ready()
        before, events = self.repair(), self.events()
        response = self.post(self.price_path, self.price(final_price="149.00", confirm_price=""))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.repair(), before)
        self.assertEqual(self.events(), events)

    def test_legacy_ready_record_with_missing_price_can_be_corrected_without_reopening(self):
        self.ready()
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET final_price=NULL WHERE id=?", (self.repair_id,))
            get_db().commit()
        before = self.repair()
        html = self.client.get(self.price_path).get_data(as_text=True)
        self.assertEqual(Inputs(html).values["expected_price"]["value"], "")
        self.assertEqual(Inputs(html).values["final_price"]["value"], "")
        response = self.post(self.price_path, self.price(expected_price="", final_price="29.95"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual((self.repair()["status"], self.repair()["final_price"], self.repair()["ready_at"]),
                         ("Prêt", 2995, before["ready_at"]))
        corrected, events = self.repair(), self.events()
        self.assertEqual(self.post(self.price_path, self.price(expected_price="")).status_code, 409)
        self.assertEqual(self.repair(), corrected)
        self.assertEqual(self.events(), events)

    def test_stale_price_or_status_snapshot_returns_conflict_without_overwriting(self):
        self.ready()
        before, events = self.repair(), self.events()
        for values in (self.price(expected_price="14800"), self.price(expected_status=COMPLETED)):
            response = self.post(self.price_path, values)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(self.repair(), before)
            self.assertEqual(self.events(), events)

    def test_price_and_handover_races_after_initial_read_are_rechecked_in_the_transaction(self):
        self.ready()
        for changed_field, changed_value in (("final_price", 20000), ("status", "Remis")):
            with self.subTest(concurrent_change=changed_field):
                self.ready()
                events = self.events()
                changed = False
                def race(table, record_id):
                    nonlocal changed
                    initial = one(table, record_id)
                    if table == "repairs" and record_id == self.repair_id and not changed:
                        changed = True
                        db = get_db()
                        db.execute(f"UPDATE repairs SET {changed_field}=? WHERE id=?", (changed_value, record_id))
                        db.commit()
                    return initial
                with patch("montek.repairs.one", side_effect=race):
                    response = self.post(self.price_path, self.price())
                self.assertTrue(changed, "The fixture must race after the first dossier read.")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.repair()[changed_field], changed_value)
                self.assertEqual(self.repair()["exit_signature"], SIGNATURE)
                self.assertEqual(self.events(), events)

    def test_nonready_and_handed_over_price_changes_are_forbidden(self):
        for status in ("À diagnostiquer", COMPLETED, "Remis"):
            with self.subTest(status=status):
                self.ready()
                with self.app.app_context():
                    get_db().execute("UPDATE repairs SET status=? WHERE id=?", (status, self.repair_id))
                    get_db().commit()
                before, events = self.repair(), self.events()
                response = self.client.get(self.price_path)
                self.assertEqual(response.status_code, 409)
                self.assertNotIn("final_price", Inputs(response.get_data(as_text=True)).values)
                self.assertEqual(self.post(self.price_path, self.price()).status_code, 409)
                self.assertEqual(self.repair(), before)
                self.assertEqual(self.events(), events)

    def test_generic_status_or_details_updates_cannot_bypass_dedicated_price_confirmation(self):
        self.ready()
        before, events = self.repair(), self.events()
        for endpoint in ("status", "update"):
            for target in ("Prêt", "Remis"):
                for confirmation in ("", "yes"):
                    with self.subTest(endpoint=endpoint, target=target, forged_confirmation=confirmation):
                        response = self.post(f"/repairs/{self.repair_id}/{endpoint}", {
                            "status": target, "expected_status": "Prêt", "final_price": "250.00",
                            "expected_price": "14900", "confirm_price": confirmation,
                            "confirm_handover": "yes", "exit_signature": SIGNATURE,
                            "due": "2030-02-01", "model": "Attempted edit"})
                        self.assertEqual(response.status_code, 422)
                        html = response.get_data(as_text=True)
                        self.assertIn(f'action="{self.price_path}"', html)
                        self.assertEqual(Inputs(html).values["final_price"]["value"], "250.00")
                        self.assertEqual(self.repair(), before)
                        self.assertEqual(self.events(), events)

    def test_ready_price_requires_csrf_and_front_desk_permission(self):
        self.ready()
        before = self.repair()
        response = self.client.post(self.price_path, data={**self.price(), "csrf_token": "bad"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.repair(), before)
        public = self.app.test_client()
        self.assertEqual(public.get(self.price_path).status_code, 302)
        public.get("/account/login")
        self.assertEqual(self.post(self.price_path, self.price(), public).status_code, 302)
        self.assertEqual(self.repair(), before)
        with self.client.session_transaction() as state:
            state["customer_mode"] = True
        self.assertEqual(self.client.get(self.price_path).status_code, 302)
        self.assertEqual(self.post(self.price_path, self.price()).status_code, 302)
        self.assertEqual(self.repair(), before)
        with self.client.session_transaction() as state:
            state.pop("customer_mode")
        tech = self.accounts.member()
        self.assertEqual(tech.get(self.price_path).status_code, 403)
        self.assertEqual(self.post(self.price_path, self.price(), tech).status_code, 403)
        self.assertEqual(self.repair(), before)
        desk = self.accounts.member("desk", "front_desk")
        self.assertEqual(desk.get(self.price_path).status_code, 200)
        self.assertEqual(self.post(self.price_path, self.price(), desk).status_code, 302)
        self.assertEqual(self.repair()["final_price"], 17549)
        self.assertIn("Member desk", self.events()[-1]["description"])


if __name__ == "__main__":
    unittest.main()
