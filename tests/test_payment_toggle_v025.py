"""Independent payment controls must never overwrite another payment or amount."""
import unittest
from unittest.mock import patch

from tests import test_auth_v012 as account_fixture
from montek.db import get_db
from montek.repair_billing import billing_summary
from montek.services import create_repair


FIRST = "2026-10-14T10:00:00+00:00"
SECOND = "2026-10-14T11:00:00+00:00"
THIRD = "2026-10-14T12:00:00+00:00"


class PaymentToggleV025Tests(unittest.TestCase):
    tearDown = account_fixture.AccountTests.tearDown
    post = account_fixture.AccountTests.post
    bootstrap = account_fixture.AccountTests.bootstrap
    create_member = account_fixture.AccountTests.create_member
    login = account_fixture.AccountTests.login
    member = account_fixture.AccountTests.member
    user = account_fixture.AccountTests.user

    def setUp(self):
        account_fixture.AccountTests.setUp(self)
        self.assertEqual(self.bootstrap().status_code, 302)
        with self.app.app_context():
            self.repair_id = create_repair({"client": "Payment Client", "contact": "5145550100",
                "model": "Payment Test Laptop", "problem": "Battery", "accessories": "Charger",
                "location": "A2", "due": "2030-01-01"})
            get_db().execute("UPDATE repairs SET estimated_price=10000 WHERE id=?", (self.repair_id,))
            get_db().commit()
        self.path = f"/repairs/{self.repair_id}/payment"

    def row(self):
        with self.app.app_context():
            return dict(get_db().execute("SELECT * FROM repairs WHERE id=?", (self.repair_id,)).fetchone())

    def summary(self):
        with self.app.app_context():
            return billing_summary(get_db().execute("SELECT * FROM repairs WHERE id=?", (self.repair_id,)).fetchone())

    def fields(self, target="repair", paid="1"):
        row = self.row()
        summary = self.summary()
        amount = 3500 if target == "diagnostic" else summary["repair_amount"]
        return {"target": target, "paid": paid,
            "expected_paid": "1" if summary[f"{target}_paid"] else "0",
            "expected_amount": "" if amount is None else str(amount),
            "expected_paid_at": row[f"{target}_paid_at"]}

    def pay(self, target="repair", paid="1", client=None, stamp=FIRST, **changes):
        fields = {**self.fields(target, paid), **changes}
        with patch("montek.repair_billing.now", return_value=stamp):
            return self.post(self.path, fields, client=client)

    def assert_only_changed(self, before, allowed):
        after = self.row()
        self.assertEqual({key: value for key, value in before.items() if key not in allowed},
                         {key: value for key, value in after.items() if key not in allowed})
        return after

    def test_diagnostic_button_changes_only_diagnostic_and_keeps_repair_payment(self):
        self.assertEqual(self.pay().status_code, 302)
        before = self.row()
        self.assertEqual(self.pay("diagnostic", stamp=SECOND).status_code, 302)
        after = self.assert_only_changed(before, {"diagnostic_paid", "diagnostic_paid_at"})
        self.assertEqual((after["diagnostic_paid"], after["diagnostic_paid_at"]), (1, SECOND))
        before = after
        self.assertEqual(self.pay("diagnostic", "0", stamp=THIRD).status_code, 302)
        after = self.assert_only_changed(before, {"diagnostic_paid", "diagnostic_paid_at"})
        self.assertEqual((after["diagnostic_paid"], after["diagnostic_paid_at"]), (0, ""))

    def test_repair_button_changes_only_repair_payment_and_keeps_diagnostic(self):
        self.assertEqual(self.pay("diagnostic").status_code, 302)
        before = self.row()
        self.assertEqual(self.pay(stamp=SECOND).status_code, 302)
        after = self.assert_only_changed(before, {"repair_paid", "repair_paid_at", "repair_paid_amount"})
        self.assertEqual((after["repair_paid"], after["repair_paid_at"], after["repair_paid_amount"]),
                         (1, SECOND, 10000))
        before = after
        self.assertEqual(self.pay(paid="0", stamp=THIRD).status_code, 302)
        after = self.assert_only_changed(before, {"repair_paid", "repair_paid_at", "repair_paid_amount"})
        self.assertEqual((after["repair_paid"], after["repair_paid_at"], after["repair_paid_amount"]),
                         (0, "", None))

    def test_paid_retries_preserve_timestamp_and_repayment_gets_fresh_timestamp(self):
        for target in ("diagnostic", "repair"):
            with self.subTest(target=target):
                self.assertEqual(self.pay(target).status_code, 302)
                paid = self.row()
                self.assertEqual(self.pay(target, stamp=SECOND).status_code, 302)
                self.assertEqual(self.row(), paid)
                self.assertEqual(self.pay(target, "0", stamp=SECOND).status_code, 302)
                self.assertEqual(self.pay(target, stamp=THIRD).status_code, 302)
                self.assertEqual(self.row()[f"{target}_paid_at"], THIRD)

    def test_repair_requires_known_payable_but_accepts_zero_dollars(self):
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET estimated_price=NULL WHERE id=?", (self.repair_id,))
            get_db().commit()
        before = self.row()
        self.pay()
        self.assertEqual(self.row(), before)
        # A missing repair estimate never prevents recording the separate diagnostic.
        self.assertEqual(self.pay("diagnostic").status_code, 302)
        self.assertEqual(self.row()["diagnostic_paid"], 1)
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET estimated_price=0 WHERE id=?", (self.repair_id,))
            get_db().commit()
        self.assertEqual(self.pay(stamp=SECOND).status_code, 302)
        after = self.row()
        self.assertEqual((after["repair_paid"], after["repair_paid_amount"], after["repair_paid_at"]),
                         (1, 0, SECOND))

    def test_repair_uses_final_price_before_manual_estimate_and_never_changes_either(self):
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET status='Prêt',estimated_price=19000,final_price=15000 WHERE id=?",
                             (self.repair_id,))
            get_db().commit()
        before = self.row()
        self.pay(expected_amount="19000")
        self.assertEqual(self.row(), before)
        self.assertEqual(self.pay().status_code, 302)
        after = self.assert_only_changed(before, {"repair_paid", "repair_paid_at", "repair_paid_amount"})
        self.assertEqual(after["repair_paid_amount"], 15000)

    def test_stale_payable_is_rejected_for_both_pay_and_unpay(self):
        stale_unpaid = self.fields()
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET estimated_price=20000 WHERE id=?", (self.repair_id,))
            get_db().commit()
        before = self.row()
        self.post(self.path, stale_unpaid)
        self.assertEqual(self.row(), before)
        self.assertEqual(self.pay().status_code, 302)
        stale_paid = self.fields(paid="0")
        # Another colleague changed the price and recorded its replacement payment.
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET estimated_price=30000,repair_paid_amount=30000 WHERE id=?",
                             (self.repair_id,))
            get_db().commit()
        before = self.row()
        self.post(self.path, stale_paid)
        self.assertEqual(self.row(), before)

    def test_stale_state_or_timestamp_cannot_overwrite_a_newer_payment(self):
        for target in ("diagnostic", "repair"):
            with self.subTest(target=target):
                old_unpaid = self.fields(target)
                self.assertEqual(self.pay(target).status_code, 302)
                before = self.row()
                self.post(self.path, old_unpaid)
                self.assertEqual(self.row(), before)
                old_paid = self.fields(target, "0")
                self.pay(target, "0", stamp=SECOND)
                self.pay(target, stamp=THIRD)
                before = self.row()
                # Paid -> unpaid -> paid returns to the same flag; its date distinguishes it.
                self.post(self.path, old_paid)
                self.assertEqual(self.row(), before)

    def test_other_payment_can_change_without_invalidating_current_target_form(self):
        diagnosis_form = self.fields("diagnostic")
        self.pay()
        before = self.row()
        with patch("montek.repair_billing.now", return_value=SECOND):
            self.assertEqual(self.post(self.path, diagnosis_form).status_code, 302)
        after = self.assert_only_changed(before, {"diagnostic_paid", "diagnostic_paid_at"})
        self.assertEqual((after["repair_paid"], after["diagnostic_paid"]), (1, 1))

    def test_invalid_missing_target_state_amount_or_date_leave_all_fields_unchanged(self):
        good = self.fields()
        invalid = []
        for field in ("target", "paid", "expected_paid", "expected_amount", "expected_paid_at"):
            invalid.append({key: value for key, value in good.items() if key != field})
        for key, values in {"target": ("", "both", "repair_paid", "../diagnostic"),
                            "paid": ("", "true", "2", "-1"),
                            "expected_paid": ("", "true", "2"),
                            "expected_amount": ("", "100.00", "-1", "NaN", "100000001"),
                            "expected_paid_at": ("forged", FIRST)}.items():
            invalid.extend({**good, key: value} for value in values)
        before = self.row()
        for fields in invalid:
            with self.subTest(fields=fields):
                self.post(self.path, fields)
                self.assertEqual(self.row(), before)
        self.pay("diagnostic", expected_amount="3501")
        self.assertEqual(self.row(), before)

    def test_financial_fields_cannot_piggyback_on_either_control(self):
        before = self.row()
        for target in ("diagnostic", "repair"):
            for key in ("estimated_price", "final_price", "diagnostic_paid", "repair_paid"):
                with self.subTest(target=target, key=key):
                    response = self.post(self.path, {**self.fields(target), key: "1"})
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(self.row(), before)

    def test_billing_roles_allowed_technician_and_logged_out_denied(self):
        before = self.row()
        tech = self.member("payment-tech")
        self.assertEqual(self.post(self.path, self.fields(), client=tech).status_code, 403)
        self.assertEqual(self.row(), before)
        guest = self.app.test_client()
        guest.get("/account/login")
        response = self.post(self.path, self.fields(), client=guest)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/account/login", response.location)
        self.assertEqual(self.row(), before)
        for username, role in (("payment-desk", "front_desk"), ("payment-manager", "manager")):
            staff = self.member(username, role)
            self.assertEqual(self.pay(client=staff).status_code, 302)
            self.assertEqual(self.row()["repair_paid"], 1)
            self.assertEqual(self.pay(paid="0", client=staff).status_code, 302)
            self.assertEqual(self.row()["repair_paid"], 0)
        self.assertEqual(self.pay().status_code, 302)
        self.assertEqual(self.row()["repair_paid"], 1)

    def test_csrf_and_customer_kiosk_cannot_change_payment(self):
        before = self.row()
        self.assertEqual(self.client.post(self.path, data=self.fields()).status_code, 400)
        self.assertEqual(self.client.post(self.path, data={**self.fields(), "csrf_token": "wrong"}).status_code, 400)
        self.assertEqual(self.row(), before)
        self.client.get("/intakes")
        self.assertEqual(self.post("/intake/start", {"kind": "intake"}).status_code, 302)
        response = self.post(self.path, self.fields())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/intake", response.location)
        self.assertEqual(self.row(), before)

    def legacy_fields(self):
        row = self.row()
        summary = self.summary()
        return {"diagnostic_paid": "0", "repair_paid": "0", "estimated_price": "100.00",
                "expected_amount": str(summary["repair_amount"]),
                **{"expected_" + flag: str(int(summary[flag]))
                   for flag in ("diagnostic_paid", "repair_paid")},
                **{"expected_" + flag + "_at": row[flag + "_at"]
                   for flag in ("diagnostic_paid", "repair_paid")}}

    def test_old_global_form_without_each_payment_snapshot_cannot_change_anything(self):
        self.pay()
        self.pay("diagnostic")
        before = self.row()
        fields = self.legacy_fields()
        guard_keys = ("expected_diagnostic_paid", "expected_repair_paid",
                      "expected_diagnostic_paid_at", "expected_repair_paid_at")
        old_v024 = {key: value for key, value in fields.items() if key not in guard_keys}
        self.post(f"/repairs/{self.repair_id}/billing", old_v024)
        self.assertEqual(self.row(), before)
        for missing in guard_keys:
            with self.subTest(missing=missing):
                self.post(f"/repairs/{self.repair_id}/billing",
                          {key: value for key, value in fields.items() if key != missing})
                self.assertEqual(self.row(), before)

    def test_old_global_form_rejects_stale_state_and_date_of_either_payment(self):
        for target in ("diagnostic", "repair"):
            with self.subTest(target=target):
                old_unpaid = self.legacy_fields()
                self.pay(target)
                before = self.row()
                self.post(f"/repairs/{self.repair_id}/billing", old_unpaid)
                self.assertEqual(self.row(), before)
                old_paid = self.legacy_fields()
                self.pay(target, "0", stamp=SECOND)
                self.pay(target, stamp=THIRD)
                before = self.row()
                self.post(f"/repairs/{self.repair_id}/billing", old_paid)
                self.assertEqual(self.row(), before)


if __name__ == "__main__":
    unittest.main()
