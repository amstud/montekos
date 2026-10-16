"""Owner subscription invoices: financial boundaries and administrative audit trail."""
import csv
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from montek import create_app
from montek.db import get_db
from montek.owner_billing import parse_amount, subscription_amount


class OwnerBillingAmountTests(unittest.TestCase):
    def test_minimum_one_percent_half_up_rounding_and_no_implicit_cap(self):
        for receipts, expected in ((0, 6900), (500000, 6900), (690000, 6900),
                                   (1000000, 10000), (1000049, 10000),
                                   (1000050, 10001), (3000000, 30000)):
            with self.subTest(receipts=receipts):
                self.assertEqual(subscription_amount(receipts), expected)

    def test_subscription_rejects_negative_fractional_and_unbounded_inputs(self):
        for value in (-1, 1.5, "10000", True, None, 10 ** 30):
            with self.subTest(value=value), self.assertRaises(ValueError):
                subscription_amount(value)

    def test_amount_parser_preserves_exact_cents_and_french_decimals(self):
        for value, expected in (("0", 0), ("69", 6900), ("69.5", 6950),
                                ("10000.50", 1000050), ("10000,50", 1000050),
                                ("1000000000.00", 100000000000)):
            with self.subTest(value=value):
                self.assertEqual(parse_amount(value), expected)

    def test_amount_parser_rejects_ambiguous_or_excessive_financial_inputs(self):
        for value in ("", "-1", "+1", "1.001", "1,001", "1e3", "NaN", "Infinity",
                      "1,000.00", "1 000", "1000000000.01", "9" * 1000):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_amount(value)

    def test_signed_net_receipts_are_explicit_and_keep_exact_bounds(self):
        for value, expected in (("-123.45", -12345), ("-123,45", -12345),
                                ("-0.01", -1), ("-1000000000.00", -100000000000)):
            with self.subTest(value=value):
                self.assertEqual(parse_amount(value, allow_negative=True), expected)
                with self.assertRaises(ValueError):
                    parse_amount(value)
        for value in ("-1000000000.01", "-1.001", "-1e3", "--1", "+-1", "+1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_amount(value, allow_negative=True)


class OwnerBillingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config = {"TESTING": True, "AUTH_REQUIRED": True, "SKIP_DEFAULT_ACCOUNTS": True,
                       "OWNER_BILLING_ENABLED": True, "SECRET_KEY": "owner-billing-test",
                       "DATABASE": str(root / "test.sqlite"), "UPLOAD_FOLDER": str(root / "photos")}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.client.get("/account/setup")
        self.assertEqual(self.post("/account/setup", {
            "name": "Montek Admin", "username": "admin", "email": "admin@example.test",
            "password": "owner-test-passphrase", "password_confirm": "owner-test-passphrase",
        }).status_code, 302)
        self.today = patch("montek.owner_billing.billing_today", return_value=date(2026, 2, 10))
        self.today.start()
        self.addCleanup(self.today.stop)
        self.timestamp = patch("montek.owner_billing._now", return_value="2026-02-10T12:00:00+00:00")
        self.timestamp.start()
        self.addCleanup(self.timestamp.stop)

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        with client.session_transaction() as saved:
            token = saved.get("csrf_token", "")
        return client.post(path, data={**(data or {}), "csrf_token": token}, **kwargs)

    def rows(self, table):
        self.assertIn(table, {"owner_billing_settings", "owner_billing_merchants",
                              "owner_billing_invoices", "owner_billing_events"})
        with self.app.app_context():
            return [dict(row) for row in get_db().execute(f"SELECT * FROM {table} ORDER BY id")]

    def settings(self, **changes):
        values = {"name": "Montek OS Inc.", "email": "billing@montek.example",
                  "address": "100 rue Test, Montréal", "tps_registration": "",
                  "tvq_registration": "", "tps_rate": "0", "tvq_rate": "0", **changes}
        return self.post("/owner-billing/settings", values)

    def merchant(self, **changes):
        values = {"name": "Atelier Test", "email": "atelier@example.test",
                  "address": "200 rue Exemple, Québec", "active": "1", **changes}
        before = len(self.rows("owner_billing_merchants"))
        response = self.post("/owner-billing/merchants", values)
        self.assertEqual(response.status_code, 302)
        merchants = self.rows("owner_billing_merchants")
        if "merchant_id" not in changes:
            self.assertEqual(len(merchants), before + 1)
            return merchants[-1]["id"]
        return int(changes["merchant_id"])

    def invoice(self, merchant_id=None, **changes):
        if merchant_id is None:
            merchant_id = self.merchant()
        values = {"merchant_id": str(merchant_id), "period": "2026-01", "receipts": "10000.00",
                  "evidence": "Relevé Square janvier 2026 : encaissé HT, remboursements déduits.", **changes}
        return self.post("/owner-billing/invoices", values)

    def issued(self, **changes):
        self.assertEqual(self.settings().status_code, 302)
        self.assertEqual(self.invoice(**changes).status_code, 302)
        invoices = self.rows("owner_billing_invoices")
        self.assertEqual(len(invoices), 1)
        return invoices[0]

    def member(self, role):
        self.assertEqual(self.post("/accounts", {
            "name": role, "username": role, "email": role + "@example.test",
            "role": role, "password": "member-test-passphrase",
        }).status_code, 302)
        client = self.app.test_client()
        client.get("/account/login")
        self.assertEqual(self.post("/account/login", {
            "identifier": role, "password": "member-test-passphrase",
        }, client=client).status_code, 302)
        return client

    def test_disabled_feature_is_unavailable_even_to_an_administrator(self):
        self.app.config["OWNER_BILLING_ENABLED"] = False
        self.assertEqual(self.client.get("/owner-billing").status_code, 404)
        self.assertEqual(self.post("/owner-billing/settings", {"name": "Hidden"}).status_code, 404)
        self.app.config["AUTH_REQUIRED"] = False
        self.assertEqual(self.client.get("/owner-billing/export.csv").status_code, 404)

    def test_anonymous_users_cannot_access_invoices_or_export(self):
        anonymous = self.app.test_client()
        for path in ("/owner-billing", "/owner-billing/invoices/1", "/owner-billing/export.csv"):
            with self.subTest(path=path):
                response = anonymous.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/account/login", response.location)

    def test_disabling_legacy_auth_does_not_expose_owner_billing(self):
        self.app.config["AUTH_REQUIRED"] = False
        self.assert_login_required(self.app.test_client().get("/owner-billing"))
        self.assertEqual(self.client.get("/owner-billing").status_code, 200)

    def test_owner_authentication_bypasses_legacy_lan_pin_without_redirect_loops(self):
        self.app.config.update(AUTH_REQUIRED=False, LAN_PIN="2468")
        for path in ("/", "/owner-billing", "/database"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        fresh = self.app.test_client()
        self.assertEqual(fresh.get("/account/login").status_code, 200)
        response = self.post("/account/login", {"identifier": "admin", "password": "owner-test-passphrase"}, client=fresh)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, "/")
        self.assertEqual(fresh.get("/owner-billing").status_code, 200)

    def test_non_admin_roles_cannot_read_or_change_owner_billing(self):
        for role in ("manager", "technician", "front_desk"):
            client = self.member(role)
            for path in ("/owner-billing", "/owner-billing/invoices/1", "/owner-billing/export.csv"):
                with self.subTest(role=role, path=path):
                    self.assertEqual(client.get(path).status_code, 403)
            for path in ("/owner-billing/settings", "/owner-billing/merchants", "/owner-billing/invoices",
                         "/owner-billing/invoices/1/payment-link", "/owner-billing/invoices/1/paid",
                         "/owner-billing/invoices/1/cancel"):
                with self.subTest(role=role, path=path):
                    self.assertEqual(self.post(path, client=client).status_code, 403)
        self.assertEqual(self.rows("owner_billing_invoices"), [])

    def test_write_actions_require_csrf(self):
        response = self.client.post("/owner-billing/merchants", data={
            "name": "No CSRF", "email": "no@example.test", "active": "1",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.rows("owner_billing_merchants"), [])

    def assert_login_required(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, "/account/login")

    def account_rows(self):
        with self.app.app_context():
            return [dict(row) for row in get_db().execute("SELECT * FROM users ORDER BY id")]

    def assert_database_denied(self, client, authenticated=False):
        for path in ("/database", "/database/download"):
            with self.subTest(path=path):
                response = client.get(path)
                try:
                    if authenticated:
                        self.assertEqual(response.status_code, 403)
                    else:
                        self.assert_login_required(response)
                finally:
                    response.close()
        response = self.post("/database/check", client=client)
        if authenticated:
            self.assertEqual(response.status_code, 403)
        else:
            self.assert_login_required(response)

    def test_enabled_operator_feature_protects_full_database_without_legacy_auth(self):
        self.app.config["AUTH_REQUIRED"] = False
        self.assert_database_denied(self.app.test_client())

    def test_saved_issuer_protects_database_when_feature_is_disabled(self):
        self.settings()
        self.app.config.update(OWNER_BILLING_ENABLED=False, AUTH_REQUIRED=False)
        self.assert_database_denied(self.app.test_client())

    def test_saved_merchant_protects_database_when_feature_is_disabled(self):
        self.merchant()
        self.app.config.update(OWNER_BILLING_ENABLED=False, AUTH_REQUIRED=False)
        self.assert_database_denied(self.app.test_client())

    def test_persisted_invoice_protection_survives_restart_with_feature_disabled(self):
        self.issued()
        self.app = create_app({**self.config, "OWNER_BILLING_ENABLED": False, "AUTH_REQUIRED": False})
        self.assert_database_denied(self.app.test_client())

    def test_database_rejects_non_admins_when_legacy_auth_config_is_disabled(self):
        clients = {role: self.member(role) for role in ("manager", "front_desk", "technician")}
        self.issued()
        self.app.config["AUTH_REQUIRED"] = False
        for enabled in (True, False):
            self.app.config["OWNER_BILLING_ENABLED"] = enabled
            for role, client in clients.items():
                with self.subTest(enabled=enabled, role=role):
                    self.assert_database_denied(client, authenticated=True)

    def test_legacy_open_mode_cannot_create_admin_reset_password_or_replace_recovery_mail(self):
        self.app.config["AUTH_REQUIRED"] = False
        anonymous = self.app.test_client()
        anonymous.get("/account/login")
        original = self.account_rows()
        admin = original[0]
        malicious_password = "unwanted-takeover-passphrase"
        new_admin = {"name": "Unwanted Admin", "username": "rogue-admin", "email": "rogue@example.test",
                     "role": "admin", "password": malicious_password}
        edit_admin = {"name": admin["name"], "username": admin["username"], "email": "rogue@example.test",
                      "role": "admin", "active": "1", "password": malicious_password}
        mail = {"host": "smtp.gmail.com", "port": "587", "security": "starttls",
                "username": "rogue@example.test", "sender": "rogue@example.test",
                "password": "dummy-test-credential", "public_url": "https://rogue.example.test"}
        for enabled in (True, False):
            if not enabled:
                self.settings()
            self.app.config["OWNER_BILLING_ENABLED"] = enabled
            for path, data in (("/accounts", new_admin), (f"/accounts/{admin['id']}/edit", edit_admin),
                               ("/accounts/mail", mail)):
                with self.subTest(enabled=enabled, path=path):
                    self.assert_login_required(self.post(path, data, client=anonymous))
                    self.assertEqual(self.account_rows(), original)
            self.assertFalse((Path(self.config["DATABASE"]).parent / "mail-settings.json").exists())
            for username in ("rogue-admin", "admin"):
                with self.subTest(enabled=enabled, login=username):
                    anonymous.get("/account/login")
                    self.assertEqual(self.post("/account/login", {
                        "identifier": username, "password": malicious_password}, client=anonymous).status_code, 401)

    def test_manager_cannot_promote_self_or_create_admin_with_legacy_auth_disabled(self):
        manager = self.member("manager")
        original = self.account_rows()
        manager_row = next(row for row in original if row["role"] == "manager")
        self.issued()
        self.app.config["AUTH_REQUIRED"] = False
        values = {"name": manager_row["name"], "username": manager_row["username"],
                  "email": manager_row["email"], "role": "admin", "active": "1"}
        for enabled in (True, False):
            self.app.config["OWNER_BILLING_ENABLED"] = enabled
            with self.subTest(enabled=enabled):
                self.assertEqual(self.post("/accounts", {
                    "name": "Unwanted Admin", "username": "rogue-admin", "email": "rogue@example.test",
                    "role": "admin", "password": "unwanted-admin-passphrase"}, client=manager).status_code, 403)
                self.assertEqual(self.post(f"/accounts/{manager_row['id']}/edit", values, client=manager).status_code, 403)
                self.assertEqual(self.account_rows(), original)

    def test_real_admin_can_back_up_private_billing_after_feature_is_disabled(self):
        invoice = self.issued()
        self.app.config.update(OWNER_BILLING_ENABLED=False, AUTH_REQUIRED=False)
        self.assertEqual(self.client.get("/database").status_code, 200)
        self.assertEqual(self.post("/database/check").status_code, 302)
        response = self.client.get("/database/download")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/zip")
            with zipfile.ZipFile(io.BytesIO(response.get_data())) as archive:
                snapshot = Path(self.temp.name) / "private-billing-backup.sqlite"
                snapshot.write_bytes(archive.read("montek.sqlite"))
            with sqlite3.connect(snapshot) as database:
                tables = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"owner_billing_settings", "owner_billing_merchants",
                                 "owner_billing_invoices", "owner_billing_events"}.issubset(tables))
                self.assertEqual(database.execute("SELECT number,total FROM owner_billing_invoices WHERE id=?",
                                                  (invoice["id"],)).fetchone(), (invoice["number"], invoice["total"]))
                self.assertEqual(database.execute("SELECT count(*) FROM owner_billing_events").fetchone()[0], 1)
        finally:
            response.close()

    def test_empty_ordinary_workshop_preserves_legacy_database_access(self):
        self.app.config.update(OWNER_BILLING_ENABLED=False, AUTH_REQUIRED=False)
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/database").status_code, 200)
        self.assertEqual(self.post("/database/check", client=anonymous).status_code, 302)
        response = anonymous.get("/database/download")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/zip")
        finally:
            response.close()

    def test_financial_totals_are_calculated_by_server_and_never_accept_a_cap(self):
        invoice = self.issued(receipts="30000.00", commission="1", subtotal="1", total="1", cap="199")
        self.assertEqual((invoice["receipts"], invoice["commission"], invoice["subtotal"],
                          invoice["tps"], invoice["tvq"], invoice["total"]),
                         (3000000, 30000, 30000, 0, 0, 30000))
        self.assertEqual(invoice["status"], "issued")

    def test_zero_revenue_still_issues_the_monthly_minimum(self):
        invoice = self.issued(receipts="0")
        self.assertEqual((invoice["receipts"], invoice["subtotal"], invoice["total"]), (0, 6900, 6900))

    def test_refunds_exceeding_receipts_keep_signed_net_and_charge_only_minimum(self):
        invoice = self.issued(receipts="-123.45")
        self.assertEqual((invoice["receipts"], invoice["commission"], invoice["subtotal"],
                          invoice["total"]), (-12345, 0, 6900, 6900))
        response = self.client.get("/owner-billing/export.csv")
        self.assertEqual(response.status_code, 200)
        exported = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
        self.assertEqual(len(exported), 1)
        self.assertEqual(exported[0]["Encaissements HT CAD"], "-123.45")

    def test_tax_rounding_is_independent_and_applied_to_subscription_not_receipts(self):
        self.assertEqual(self.settings(tps_rate="5", tvq_rate="9.975",
                                       tps_registration="123456789RT0001", tvq_registration="1234567890TQ0001").status_code, 302)
        self.invoice(receipts="10000.50")
        invoice = self.rows("owner_billing_invoices")[0]
        self.assertEqual((invoice["commission"], invoice["subtotal"], invoice["tps"],
                          invoice["tvq"], invoice["total"]), (10001, 10001, 500, 998, 11499))

    def test_taxes_require_registration_and_invalid_rates_do_not_replace_settings(self):
        self.settings()
        original = self.rows("owner_billing_settings")
        for changes in ({"tps_rate": "5"}, {"tvq_rate": "9.975"},
                        {"tps_rate": "-1"}, {"tvq_rate": "NaN"}):
            with self.subTest(changes=changes):
                self.assertEqual(self.settings(**changes).status_code, 302)
                self.assertEqual(self.rows("owner_billing_settings"), original)

    def test_invalid_period_receipts_evidence_or_due_date_does_not_issue_invoice(self):
        self.settings()
        merchant_id = self.merchant()
        for changes in ({"period": "2026-02"}, {"period": "2026-03"}, {"period": "2026-13"},
                        {"period": "2026-1"}, {"receipts": ""}, {"receipts": "-1.001"},
                        {"receipts": "1.001"}, {"receipts": "1e3"}, {"evidence": ""},
                        {"evidence": "   "}, {"due_date": "2026-02-09"}, {"due_date": "invalid"}):
            with self.subTest(changes=changes):
                self.assertEqual(self.invoice(merchant_id, **changes).status_code, 302)
                self.assertEqual(self.rows("owner_billing_invoices"), [])

    def test_inactive_or_unknown_merchant_cannot_be_invoiced(self):
        self.settings()
        merchant_id = self.merchant()
        self.merchant(merchant_id=str(merchant_id), active="0")
        for identifier in (merchant_id, 99999):
            with self.subTest(identifier=identifier):
                self.assertEqual(self.invoice(identifier).status_code, 302)
                self.assertEqual(self.rows("owner_billing_invoices"), [])

    def test_manual_repair_paid_flags_do_not_supply_subscription_receipts(self):
        from montek.services import create_repair

        self.settings()
        merchant_id = self.merchant()
        with self.app.app_context():
            repair_id = create_repair({"client": "Unverified repair payment", "contact": "fixture@example.test",
                                       "model": "Laptop", "problem": "Screen", "due": "2026-01-15",
                                       "accessories": "", "location": "A1"})
            get_db().execute("UPDATE repairs SET repair_paid=1,repair_paid_amount=5000000,"
                             "repair_paid_at='2026-01-15T12:00:00',final_price=5000000 WHERE id=?", (repair_id,))
            get_db().commit()
        self.invoice(merchant_id, receipts="")
        self.assertEqual(self.rows("owner_billing_invoices"), [])
        self.invoice(merchant_id, receipts="0")
        invoice = self.rows("owner_billing_invoices")[0]
        self.assertEqual((invoice["receipts"], invoice["total"]), (0, 6900))

    def test_duplicate_month_is_rejected_and_cancellation_keeps_original_then_allows_reissue(self):
        original = self.issued()
        self.invoice(original["merchant_id"], receipts="20000")
        self.assertEqual(self.rows("owner_billing_invoices"), [original])
        path = f"/owner-billing/invoices/{original['id']}/cancel"
        for changes in ({"reason": "Correction", "confirm": ""}, {"reason": "", "confirm": "ANNULER"}):
            self.assertEqual(self.post(path, changes).status_code, 302)
            self.assertEqual(self.rows("owner_billing_invoices")[0]["status"], "issued")
        self.assertEqual(self.post(path, {"reason": "Correction du relevé", "confirm": "ANNULER"}).status_code, 302)
        self.invoice(original["merchant_id"], receipts="20000")
        invoices = self.rows("owner_billing_invoices")
        self.assertEqual(len(invoices), 2)
        self.assertEqual((invoices[0]["status"], invoices[1]["status"]), ("cancelled", "issued"))
        self.assertEqual(invoices[0]["total"], original["total"])
        self.assertNotEqual(invoices[0]["id"], invoices[1]["id"])
        self.assertEqual(invoices[1]["total"], 20000)

    def test_payment_link_is_not_payment_and_unsafe_links_are_rejected(self):
        invoice = self.issued()
        path = f"/owner-billing/invoices/{invoice['id']}/payment-link"
        for value in ("http://square.link/u/test", "javascript:alert(1)", "https://example.test/pay",
                      "https://square.link.evil.test/pay", "https://square.link@evil.test/pay",
                      "https://user:secret@square.link/u/test", "https://square.link:444/u/test"):
            with self.subTest(value=value):
                self.assertEqual(self.post(path, {"payment_url": value}).status_code, 302)
                current = self.rows("owner_billing_invoices")[0]
                self.assertEqual(current["status"], "issued")
                self.assertFalse(current.get("payment_url"))
        for host in ("square.link", "squareup.com", "checkout.square.site", "buy.stripe.com",
                     "checkout.stripe.com", "invoice.stripe.com"):
            url = f"https://{host}/payment-test"
            with self.subTest(host=host):
                self.assertEqual(self.post(path, {"payment_url": url}).status_code, 302)
                current = self.rows("owner_billing_invoices")[0]
                self.assertEqual(current["payment_url"], url)
                self.assertEqual(current["status"], "issued")

    def test_paid_requires_reference_date_and_confirmation_and_cannot_be_cancelled(self):
        invoice = self.issued()
        path = f"/owner-billing/invoices/{invoice['id']}/paid"
        valid = {"payment_reference": "Square transaction TEST-123", "paid_date": "2026-02-10", "confirm": "CONFIRMER"}
        for change in ({"payment_reference": ""}, {"paid_date": "bad-date"}, {"paid_date": ""},
                       {"paid_date": "2026-02-09"}, {"paid_date": "2026-02-11"}, {"confirm": ""}):
            with self.subTest(change=change):
                self.assertEqual(self.post(path, {**valid, **change}).status_code, 302)
                self.assertEqual(self.rows("owner_billing_invoices")[0]["status"], "issued")
        self.assertEqual(self.post(path, valid).status_code, 302)
        paid = self.rows("owner_billing_invoices")[0]
        self.assertEqual(paid["status"], "paid")
        self.assertEqual(paid["payment_reference"], valid["payment_reference"])
        events = self.rows("owner_billing_events")
        self.post(path, {**valid, "payment_reference": "overwrite"})
        self.post(f"/owner-billing/invoices/{invoice['id']}/cancel", {"reason": "Erase paid", "confirm": "ANNULER"})
        self.invoice(invoice["merchant_id"], receipts="20000")
        self.assertEqual(self.rows("owner_billing_invoices"), [paid])
        self.assertEqual(self.rows("owner_billing_events"), events)

    def test_issue_date_uses_toronto_day_for_display_and_payment_validation(self):
        self.app.config["WORKSHOP_TIMEZONE"] = "America/Toronto"
        with patch("montek.owner_billing._now", return_value="2026-02-11T02:00:00+00:00"):
            invoice = self.issued()
        self.assertEqual(invoice["created_at"], "2026-02-11T02:00:00+00:00")
        path = f"/owner-billing/invoices/{invoice['id']}"
        detail = self.client.get(path)
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b'min="2026-02-10"', detail.data)
        printable = self.client.get(path + "?print=1")
        self.assertEqual(printable.status_code, 200)
        self.assertIn("Date d’émission</dt><dd>2026-02-10</dd>", printable.data.decode("utf-8"))
        self.assertNotIn(b"2026-02-11", printable.data)
        self.assertEqual(self.post(path + "/paid", {
            "payment_reference": "TEST-TORONTO-DATE", "paid_date": "2026-02-10",
            "confirm": "CONFIRMER"}).status_code, 302)
        self.assertEqual(self.rows("owner_billing_invoices")[0]["status"], "paid")

    def test_audit_failure_rolls_back_invoice_creation(self):
        self.settings()
        merchant_id = self.merchant()
        with patch("montek.owner_billing._event", side_effect=ValueError("Audit write failed")):
            self.assertEqual(self.invoice(merchant_id).status_code, 302)
        self.assertEqual(self.rows("owner_billing_invoices"), [])
        self.assertEqual(self.rows("owner_billing_events"), [])
        self.invoice(merchant_id)
        self.assertEqual(len(self.rows("owner_billing_invoices")), 1)

    def test_audit_failure_rolls_back_payment_confirmation(self):
        invoice = self.issued()
        events = self.rows("owner_billing_events")
        with patch("montek.owner_billing._event", side_effect=ValueError("Audit write failed")):
            self.assertEqual(self.post(f"/owner-billing/invoices/{invoice['id']}/paid", {
                "payment_reference": "TEST-ROLLBACK", "paid_date": "2026-02-10",
                "confirm": "CONFIRMER"}).status_code, 302)
        self.assertEqual(self.rows("owner_billing_invoices"), [invoice])
        self.assertEqual(self.rows("owner_billing_events"), events)

    def test_audit_retains_administrator_and_order_of_payment_actions(self):
        invoice = self.issued()
        self.post(f"/owner-billing/invoices/{invoice['id']}/payment-link", {
            "payment_url": "https://square.link/u/test"})
        self.post(f"/owner-billing/invoices/{invoice['id']}/paid", {
            "payment_reference": "TEST-AUDIT", "paid_date": "2026-02-10", "confirm": "CONFIRMER"})
        events = self.rows("owner_billing_events")
        self.assertEqual([row["event"] for row in events], ["issued", "payment_link", "paid"])
        self.assertEqual({row["actor"] for row in events}, {"admin"})
        self.assertEqual({row["invoice_id"] for row in events}, {invoice["id"]})

    def test_cancelled_invoice_cannot_be_marked_paid(self):
        invoice = self.issued()
        self.post(f"/owner-billing/invoices/{invoice['id']}/cancel", {"reason": "Erreur", "confirm": "ANNULER"})
        self.post(f"/owner-billing/invoices/{invoice['id']}/paid", {
            "payment_reference": "TEST", "paid_date": "2026-02-10", "confirm": "CONFIRMER"})
        self.assertEqual(self.rows("owner_billing_invoices")[0]["status"], "cancelled")

    def test_issued_invoice_snapshots_survive_issuer_and_merchant_edits(self):
        invoice = self.issued()
        issuer_snapshot = json.loads(invoice["issuer_json"])
        merchant_snapshot = json.loads(invoice["merchant_json"])
        self.assertEqual(issuer_snapshot["name"], "Montek OS Inc.")
        self.assertEqual(merchant_snapshot["name"], "Atelier Test")
        self.settings(name="New Issuer Name", email="newissuer@example.test")
        self.merchant(merchant_id=str(invoice["merchant_id"]), name="New Merchant Name", email="newmerchant@example.test")
        self.assertEqual(self.rows("owner_billing_invoices")[0], invoice)
        detail = self.client.get(f"/owner-billing/invoices/{invoice['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"Montek OS Inc.", detail.data)
        self.assertIn(b"Atelier Test", detail.data)
        self.assertNotIn(b"New Merchant Name", detail.data)
        self.assertEqual(self.client.get(f"/owner-billing/invoices/{invoice['id']}?print=1").status_code, 200)

    def test_export_neutralizes_spreadsheet_formulas_and_keeps_cancelled_invoices(self):
        self.settings()
        malicious = '=HYPERLINK("https://example.test","open")'
        merchant_id = self.merchant(name=malicious)
        self.invoice(merchant_id)
        invoice = self.rows("owner_billing_invoices")[0]
        self.post(f"/owner-billing/invoices/{invoice['id']}/cancel", {"reason": "Audit retained", "confirm": "ANNULER"})
        response = self.client.get("/owner-billing/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.content_type)
        exported = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
        self.assertEqual(len(exported), 2)
        self.assertIn("cancelled", exported[1])
        self.assertNotIn(malicious, exported[1])
        self.assertTrue(any(cell.endswith(malicious) for cell in exported[1]))
        for cell in exported[1]:
            self.assertFalse(cell.lstrip().startswith(("=", "+", "-", "@")), cell)


if __name__ == "__main__":
    unittest.main()
