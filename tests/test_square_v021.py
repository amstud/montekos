"""Square integration contracts using only fake data and mocked HTTP responses."""
import copy
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

import test_auth_v012 as auth_fixtures
import test_sales_v019 as fixtures
from montek.db import get_db
from montek.sales import validate_invoice_records
from montek.square_settings import credential_hash, public_settings, read_settings, settings_path, write_settings
from montek.square_terminal import (API_VERSION, SANDBOX_CAD_DEVICE, NoRedirect, SquareError, _apply_checkout,
                                    _request, assert_restore_safe)


class SquareTests(fixtures._SalesFixture):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            self.config = {"environment": "sandbox", "enabled": True,
                "access_token": "FAKE-SECRET-NOT-A-REAL-SQUARE-TOKEN", "location_id": "LOCATION_TEST",
                "device_id": "DEVICE_TEST", "device_name": "Terminal fictif"}
            write_settings(self.config)
            get_db().execute("INSERT INTO square_locations VALUES(?,?,?,?,?,?)", ("LOCATION_TEST", "sandbox", credential_hash(self.config), "Atelier fictif", "CAD", "CA"))
            get_db().commit()

    def settings_post(self, **changes):
        fields = {"environment": "sandbox", "enabled": "1", "location_id": "LOCATION_TEST", **changes}
        with self.client.session_transaction() as saved:
            token = saved["csrf_token"]
        return self.client.post("/square", data={**fields, "csrf_token": token}, headers={"Accept": "application/json"})

    def square_checkout(self, state=None, **extra):
        state = state or self.state()
        return self.post("/square/checkout", {"revision": str(state["revision"]),
                         "checkout_key": state["checkout_key"], "customer_name": "Client fictif", **extra})

    def attempt(self):
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM square_payment_attempts ORDER BY id DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    def remote(self, status="PENDING", attempt=None, **changes):
        row = attempt or self.attempt()
        response = {"id": "CHECKOUT_TEST_012345", "amount_money": {"amount": json.loads(row["snapshot"])["state"]["total"], "currency": "CAD"},
                    "reference_id": row["reference_id"], "location_id": "LOCATION_TEST",
                    "device_options": {"device_id": "DEVICE_TEST"}, "status": status}
        if status == "COMPLETED":
            response["payment_ids"] = ["PAYMENT_TEST_012345"]
        elif status == "CANCELED":
            response["cancel_reason"] = "SELLER_CANCELED"
        return {**response, **changes}

    def payment(self, **changes):
        row = self.attempt()
        money = {"amount": json.loads(row["snapshot"])["state"]["total"], "currency": "CAD"}
        return {"id": "PAYMENT_TEST_012345", "amount_money": money, "total_money": dict(money),
                "status": "COMPLETED", "source_type": "CARD", "location_id": "LOCATION_TEST",
                "reference_id": row["reference_id"], "terminal_checkout_id": "CHECKOUT_TEST_012345", **changes}

    def pending(self):
        state = self.add().get_json()
        with patch("montek.square_terminal._request", side_effect=lambda *args: {"checkout": self.remote()}) as network:
            response = self.square_checkout(state)
        self.assertEqual(response.status_code, 200, response.get_json())
        return state, response.get_json()["attempt"], network

    def complete(self, attempt_id=None, payment=None):
        attempt_id = attempt_id or self.attempt()["id"]
        with patch("montek.square_terminal._request", side_effect=[{"checkout": self.remote("COMPLETED")},
                    {"payment": payment or self.payment()}]):
            return self.post(f"/square/checkout/{attempt_id}/refresh")

    def test_private_settings_are_masked_and_isolated_from_application_instance(self):
        with self.app.app_context():
            public = public_settings()
            self.assertTrue(public["configured"])
            self.assertNotIn("access_token", public)
            self.assertEqual(settings_path().parent, Path(self.temp.name))
        response = self.client.get("/square")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.config["access_token"].encode(), response.data)
        self.assertNotIn(self.config["access_token"], json.dumps(self.state()))

    def test_new_configuration_is_disabled_and_sandbox_by_default(self):
        with self.app.app_context():
            settings_path().unlink()
            config = read_settings()
            self.assertEqual((config["environment"], config["enabled"], config["access_token"]), ("sandbox", False, ""))
        self.add()
        self.assertEqual(self.square_checkout().status_code, 409)
        self.assertEqual(self.checkout().status_code, 201)

    def test_locations_only_select_active_canadian_cad_locations(self):
        rows = [{"id": "CANADA", "name": "Montréal fictif", "status": "ACTIVE", "country": "CA", "currency": "CAD"},
                {"id": "USA", "name": "Other", "status": "ACTIVE", "country": "US", "currency": "USD"},
                {"id": "OLD", "name": "Closed", "status": "INACTIVE", "country": "CA", "currency": "CAD"}]
        with patch("montek.square_terminal._request", return_value={"locations": rows}) as network:
            response = self.post("/square/locations")
        self.assertEqual([row["id"] for row in response.get_json()["locations"]], ["CANADA"])
        self.assertEqual(network.call_args.args[1:], ("GET", "/v2/locations"))
        self.assertEqual(self.settings_post(location_id="USA").status_code, 409)
        saved = self.settings_post(location_id="CANADA").get_json()["square"]
        self.assertEqual((saved["location_id"], saved["device_id"], saved["configured"]), ("CANADA", "", False))

    def test_token_and_environment_changes_clear_pairing_without_echoing_secret(self):
        response = self.settings_post(environment="production", access_token="ANOTHER-FAKE-TOKEN")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"ANOTHER-FAKE-TOKEN", response.data)
        with self.app.app_context():
            config = read_settings()
            self.assertEqual((config["environment"], config["location_id"], config["device_id"]), ("production", "", ""))
        self.assertEqual(self.settings_post(environment="ftp").status_code, 409)

    def test_sandbox_test_device_requires_verified_cad_location_and_never_contacts_network(self):
        with patch("montek.square_terminal._request") as network:
            response = self.post("/square/test-device")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["square"]["device_id"], SANDBOX_CAD_DEVICE)
            network.assert_not_called()
        with self.app.app_context():
            config = read_settings()
            config["environment"] = "production"
            write_settings(config)
        self.assertEqual(self.post("/square/test-device").status_code, 409)

    def test_pair_code_uses_devices_api_and_resumes_unknown_idempotently(self):
        requests = []
        def capture(config, method, path, body):
            requests.append(copy.deepcopy(body))
            if len(requests) == 1:
                raise SquareError()
            return {"device_code": {"id": "CODE_TEST", "code": "ABC123", "pair_by": "2026-10-11T16:05:00Z",
                    "product_type": "TERMINAL_API", "status": "UNPAIRED", "location_id": "LOCATION_TEST"}}
        with patch("montek.square_terminal._request", side_effect=capture):
            self.assertEqual(self.post("/square/pair", {"name": "Comptoir fictif"}).status_code, 503)
            response = self.post("/square/pair", {"name": "Nouveau nom ignoré"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(requests[0]["device_code"]["product_type"], "TERMINAL_API")
        self.assertEqual(response.get_json()["pair"]["code"], "ABC123")

    def test_pair_refresh_checks_device_location_and_saves_verified_device(self):
        unpaired = {"id": "CODE_TEST", "code": "ABC123", "product_type": "TERMINAL_API", "location_id": "LOCATION_TEST", "status": "UNPAIRED"}
        with patch("montek.square_terminal._request", return_value={"device_code": unpaired}):
            pair_id = self.post("/square/pair", {"name": "Comptoir fictif"}).get_json()["pair"]["id"]
        with patch("montek.square_terminal._request", return_value={"device_code": {**unpaired, "status": "PAIRED", "device_id": "DEVICE_PAIRED"}}):
            response = self.post(f"/square/pair/{pair_id}/refresh")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["square"]["device_id"], "DEVICE_PAIRED")
        with self.app.app_context():
            self.assertEqual(read_settings()["device_id"], "DEVICE_PAIRED")

    def test_expired_pair_code_allows_a_fresh_code_without_affecting_payments(self):
        unpaired = {"id": "CODE_TEST", "code": "ABC123", "product_type": "TERMINAL_API", "location_id": "LOCATION_TEST", "status": "UNPAIRED"}
        with patch("montek.square_terminal._request", return_value={"device_code": unpaired}):
            pair_id = self.post("/square/pair").get_json()["pair"]["id"]
        with patch("montek.square_terminal._request", side_effect=SquareError("NOT_FOUND", True)):
            response = self.post(f"/square/pair/{pair_id}/refresh")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["pair"]["status"], "EXPIRED")
        self.assertEqual(self.snapshots(), ([], []))

    def test_normal_settings_form_uses_redirects_without_exposing_submitted_token(self):
        response = self.post("/square", {"environment": "invalid", "access_token": "FAKE-PRIVATE-TOKEN"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/square"))
        self.assertNotIn(b"FAKE-PRIVATE-TOKEN", response.data)
        response = self.client.get(response.location)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"FAKE-PRIVATE-TOKEN", response.data)

    def test_pending_request_only_sends_server_total_and_disables_tips(self):
        state = self.add().get_json()
        with patch("montek.square_terminal._request", side_effect=lambda *args: {"checkout": self.remote()}) as network:
            response = self.square_checkout(state, amount="1", total="1", currency="USD")
        body = network.call_args.args[3]
        self.assertEqual(body["checkout"]["amount_money"], {"amount": state["total"], "currency": "CAD"})
        self.assertFalse(body["checkout"]["device_options"]["tip_settings"]["allow_tipping"])
        self.assertFalse(body["checkout"]["payment_options"]["accept_partial_authorization"])
        self.assertEqual(response.get_json()["attempt"]["status"], "PENDING")
        self.assertIsNone(response.get_json()["attempt"]["invoice_url"])
        self.assertEqual(self.snapshots(), ([], []))

    def test_pending_blocks_cart_changes_manual_invoice_and_configuration(self):
        state, attempt, _ = self.pending()
        self.assertEqual(self.add(state=state).status_code, 422)
        self.assertEqual(self.adjust(state=state).status_code, 422)
        self.assertEqual(self.checkout(state).status_code, 422)
        with self.app.app_context():
            previous = settings_path().read_bytes()
        for values in ({"access_token": "NEW-FAKE-TOKEN"}, {"environment": "production"},
                       {"enabled": ""}, {"location_id": ""}, {"clear_token": "1"}):
            self.assertEqual(self.settings_post(**values).status_code, 409)
        self.assertEqual(self.post("/square/pair").status_code, 409)
        self.assertEqual(self.post("/square/test-device").status_code, 409)
        with self.app.app_context():
            self.assertEqual(settings_path().read_bytes(), previous)
            with self.assertRaises(ValueError):
                assert_restore_safe(get_db())
        self.assertEqual(self.state()["square_attempt"]["id"], attempt["id"])

    def test_missing_private_config_allows_only_exact_recovery_and_keeps_payment_locked(self):
        state, _, _ = self.pending()
        before = self.attempt()
        with self.app.app_context():
            settings_path().unlink()
        response = self.client.get("/square")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.config["access_token"].encode(), response.data)
        current = self.state()
        self.assertTrue(current["square"]["recovery_required"])
        self.assertFalse(current["square"]["configured"])
        self.assertTrue(current["square"]["enabled"])
        with patch("montek.square_terminal._request") as network:
            recovered = self.settings_post(action="recover", access_token=self.config["access_token"], device_id="DEVICE_TEST")
            self.assertEqual(recovered.status_code, 200, recovered.get_json())
            self.assertTrue(recovered.get_json()["square"]["configured"])
            self.assertNotIn(self.config["access_token"], json.dumps(recovered.get_json()))
            network.assert_not_called()
        self.assertEqual(self.attempt(), before)
        self.assertEqual(self.state()["checkout_key"], state["checkout_key"])
        self.assertEqual(self.add(state=state).status_code, 422)
        self.assertEqual(self.complete().get_json()["attempt"]["status"], "COMPLETED")
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_invalid_recovery_token_environment_location_device_or_activation_is_refused(self):
        self.pending()
        before = self.attempt()
        with self.app.app_context():
            settings_path().unlink()
        expected = {"action": "recover", "access_token": self.config["access_token"], "device_id": "DEVICE_TEST"}
        variants = ({"access_token": "OTHER-TOKEN"}, {"access_token": ""}, {"environment": "production"},
                    {"location_id": "OTHER"}, {"device_id": "OTHER"}, {"device_id": ""},
                    {"enabled": ""}, {"action": ""}, {"clear_token": "1"})
        with patch("montek.square_terminal._request") as network:
            for changes in variants:
                with self.subTest(changes=changes):
                    response = self.settings_post(**{**expected, **changes})
                    self.assertEqual(response.status_code, 409)
                    with self.app.app_context():
                        self.assertFalse(settings_path().exists())
                    self.assertEqual(self.attempt(), before)
            network.assert_not_called()

    def test_corrupt_private_config_can_be_recovered_without_losing_unknown_intent(self):
        state = self.add().get_json()
        with patch("montek.square_terminal._request", side_effect=SquareError()):
            self.square_checkout(state)
        original = self.attempt()
        with self.app.app_context():
            settings_path().write_text("{broken json", encoding="utf-8")
        self.assertEqual(self.client.get("/square").status_code, 200)
        self.assertEqual(self.state()["square_attempt"]["status"], "UNKNOWN")
        with patch("montek.square_terminal._request") as network:
            self.assertEqual(self.settings_post(action="recover", access_token=self.config["access_token"], device_id="DEVICE_TEST").status_code, 200)
            network.assert_not_called()
        with patch("montek.square_terminal._request", side_effect=lambda *args: {"checkout": self.remote()}) as network:
            self.assertEqual(self.square_checkout(state).status_code, 200)
        self.assertEqual(network.call_args.args[3]["idempotency_key"], original["idempotency_key"])
        self.assertEqual(self.attempt()["id"], original["id"])
        self.assertEqual(self.snapshots(), ([], []))

    def test_an_unrelated_private_connection_cannot_send_new_payment_during_recovery(self):
        self.pending()
        with self.app.app_context():
            changed = {**self.config, "environment": "production", "access_token": "DIFFERENT-FAKE-TOKEN",
                       "location_id": "OTHER_LOCATION", "device_id": "OTHER_DEVICE"}
            write_settings(changed)
        other = self.app.test_client()
        state = self.add(client=other).get_json()
        with patch("montek.square_terminal._request") as network:
            response = self.post("/square/checkout", {"revision": str(state["revision"]), "checkout_key": state["checkout_key"]}, client=other)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(self.post("/square/checkout/1/refresh").status_code, 409)
            self.assertEqual(self.checkout(state, client=other).status_code, 422)
            self.assertEqual(self.settings_post(action="recover", access_token=self.config["access_token"], device_id="DEVICE_TEST").status_code, 200)
            network.assert_not_called()
        self.assertEqual(self.complete().status_code, 200)

    def test_inconsistent_pending_connections_never_allow_credential_recovery(self):
        self.pending()
        row = self.attempt()
        with self.app.app_context():
            connection = get_db()
            # A manually assembled/restored database may contain incompatible
            # pending intentions. Never select one and discard the other.
            columns = [name for name in row if name != "id"]
            second = {**row, "owner_key": "session:" + "c" * 32, "cart_checkout_key": "d" * 32,
                      "idempotency_key": "e" * 32, "reference_id": "montek-" + "f" * 32,
                      "device_id": "OTHER_DEVICE", "remote_checkout_id": "OTHER_CHECKOUT"}
            connection.execute(f"INSERT INTO square_payment_attempts({','.join(columns)}) VALUES({','.join('?' for _ in columns)})", [second[name] for name in columns])
            connection.commit()
            settings_path().unlink()
        with patch("montek.square_terminal._request") as network:
            response = self.settings_post(action="recover", access_token=self.config["access_token"], device_id="DEVICE_TEST")
            self.assertEqual(response.status_code, 409)
            self.assertIn("plusieurs connexions", response.get_json()["message"])
            network.assert_not_called()
        with self.app.app_context():
            self.assertFalse(settings_path().exists())
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM square_payment_attempts").fetchone()[0], 2)

    def test_card_cannot_be_manually_marked_paid_when_square_enabled(self):
        state = self.add().get_json()
        self.assertEqual(self.checkout(state).status_code, 422)
        self.assertEqual(self.checkout(state, method="cash", cash_mode="amount", cash_received="20").status_code, 201)

    def test_completed_verified_payment_creates_one_durable_invoice_and_clears_cart(self):
        state, attempt, _ = self.pending()
        response = self.complete()
        self.assertEqual(response.status_code, 200, response.get_json())
        result = response.get_json()["attempt"]
        self.assertEqual(result["status"], "COMPLETED")
        self.assertTrue(result["invoice_url"].startswith("/prices/invoices/"))
        invoices, items = self.snapshots()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0]["total"], state["total"])
        self.assertEqual(invoices[0]["provider"], "square")
        self.assertEqual(json.loads(invoices[0]["square_payment_ids"]), ["PAYMENT_TEST_012345"])
        validate_invoice_records(invoices, items)
        self.assertEqual(self.state()["items"], [])
        with patch("montek.square_terminal._request") as network:
            retry = self.square_checkout(state)
            self.assertEqual(retry.get_json()["attempt"]["invoice_url"], result["invoice_url"])
            self.assertEqual(self.post(f"/square/checkout/{attempt['id']}/refresh").status_code, 200)
            network.assert_not_called()
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_timeout_replays_exact_idempotency_key_and_frozen_amount(self):
        state = self.add().get_json()
        sent = []
        def capture(config, method, path, body):
            sent.append(copy.deepcopy(body))
            if len(sent) == 1:
                raise SquareError()
            return {"checkout": self.remote()}
        with patch("montek.square_terminal._request", side_effect=capture):
            first = self.square_checkout(state)
            self.assertEqual(first.status_code, 503)
            self.assertEqual(first.get_json()["attempt"]["status"], "UNKNOWN")
            second = self.square_checkout(state)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(self.attempt()["id"], 1)

    def test_wrong_checkout_amount_currency_reference_location_device_cannot_create_invoice(self):
        self.pending()
        variants = ({"amount_money": {"amount": 1, "currency": "CAD"}},
                    {"amount_money": {"amount": 1719, "currency": "USD"}},
                    {"reference_id": "wrong"}, {"location_id": "wrong"},
                    {"device_options": {"device_id": "wrong"}}, {"id": "OTHER_CHECKOUT"})
        for changes in variants:
            with self.subTest(changes=changes), patch("montek.square_terminal._request", return_value={"checkout": self.remote("COMPLETED", **changes)}):
                response = self.post("/square/checkout/1/refresh")
                self.assertEqual(response.status_code, 409)
                self.assertIsNone(response.get_json()["attempt"]["invoice_url"])
                self.assertEqual(self.snapshots(), ([], []))

    def test_completed_checkout_alone_is_never_enough_to_claim_paid(self):
        self.pending()
        variants = ({"status": "APPROVED"}, {"status": "CANCELED"}, {"location_id": "OTHER"},
                    {"reference_id": "OTHER"}, {"terminal_checkout_id": "OTHER"}, {"source_type": "CASH"},
                    {"amount_money": {"amount": 1, "currency": "CAD"}},
                    {"total_money": {"amount": 1720, "currency": "CAD"}},
                    {"tip_money": {"amount": 1, "currency": "CAD"}},
                    {"refunded_money": {"amount": 1, "currency": "CAD"}})
        for changes in variants:
            with self.subTest(changes=changes):
                response = self.complete(payment=self.payment(**changes))
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.get_json()["attempt"]["status"], "VERIFYING")
                self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.complete().get_json()["attempt"]["status"], "COMPLETED")

    def test_payment_device_metadata_can_use_square_identifier_instead_of_terminal_serial(self):
        self.pending()
        payment = self.payment(device_details={"device_id": "square-issued-device-uuid",
                             "device_installation_id": "square-installation-uuid", "device_name": None})
        response = self.complete(payment=payment)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["attempt"]["status"], "COMPLETED")
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_missing_or_duplicate_payment_ids_remain_unverified(self):
        self.pending()
        for identifiers in (None, [], ["PAYMENT_TEST_012345"] * 2, ["bad/path"], [True]):
            with self.subTest(identifiers=identifiers), patch("montek.square_terminal._request", return_value={"checkout": self.remote("COMPLETED", payment_ids=identifiers)}):
                response = self.post("/square/checkout/1/refresh")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.attempt()["status"], "VERIFYING")
                self.assertEqual(self.snapshots(), ([], []))

    def test_payment_lookup_failure_preserves_remote_id_for_safe_reconciliation(self):
        self.pending()
        with patch("montek.square_terminal._request", side_effect=[{"checkout": self.remote("COMPLETED")}, SquareError("FORBIDDEN", True)]):
            response = self.post("/square/checkout/1/refresh")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["attempt"]["status"], "VERIFYING")
        self.assertEqual(self.attempt()["remote_checkout_id"], "CHECKOUT_TEST_012345")
        self.assertEqual(self.complete().get_json()["attempt"]["status"], "COMPLETED")

    def test_cancellation_request_keeps_cart_locked_until_square_confirms(self):
        state, attempt, _ = self.pending()
        with patch("montek.square_terminal._request", return_value={"checkout": self.remote("CANCEL_REQUESTED")}) as network:
            response = self.post("/square/checkout/1/cancel")
        self.assertEqual(response.get_json()["attempt"]["status"], "CANCEL_REQUESTED")
        self.assertEqual(network.call_args.args[1], "POST")
        self.assertTrue(network.call_args.args[2].endswith("/cancel"))
        self.assertEqual(self.add(state=state).status_code, 422)
        with patch("montek.square_terminal._request", return_value={"checkout": self.remote("CANCELED")}):
            response = self.post("/square/checkout/1/refresh")
        self.assertEqual(response.get_json()["attempt"]["status"], "CANCELED")
        self.assertEqual(self.state()["items"], state["items"])
        self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.state()["square_attempt"]["status"], "CANCELED")

    def test_failed_request_requires_explicit_retry_before_a_new_payment(self):
        state = self.add().get_json()
        with patch("montek.square_terminal._request", side_effect=SquareError("FORBIDDEN", True)):
            first = self.square_checkout(state)
        self.assertEqual(first.get_json()["attempt"]["status"], "REJECTED")
        with patch("montek.square_terminal._request") as network:
            self.assertEqual(self.square_checkout(state).get_json()["attempt"]["id"], 1)
            network.assert_not_called()
        with patch("montek.square_terminal._request", side_effect=lambda *args: {"checkout": self.remote()}):
            retry = self.square_checkout(state, retry="1")
        self.assertEqual(retry.get_json()["attempt"]["id"], 2)

    def test_timeout_and_unknown_cancellation_stay_locked_until_late_completion(self):
        state, _, _ = self.pending()
        for reason in ("TIMED_OUT", None, "UNKNOWN_REASON"):
            with patch("montek.square_terminal._request", return_value={"checkout": self.remote("CANCELED", cancel_reason=reason)}):
                response = self.post("/square/checkout/1/refresh")
            self.assertEqual(response.get_json()["attempt"]["status"], "VERIFYING")
            self.assertEqual(response.get_json()["attempt"]["remote_status"], "CANCELED")
            self.assertEqual(self.add(state=state).status_code, 422)
            self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.complete().get_json()["attempt"]["status"], "COMPLETED")
        self.assertEqual(len(self.snapshots()[0]), 1)

    def cancel_fixture(self):
        state, _, _ = self.pending()
        with patch("montek.square_terminal._request", return_value={"checkout": self.remote("CANCELED")}):
            response = self.post("/square/checkout/1/cancel")
        self.assertEqual(response.get_json()["attempt"]["status"], "CANCELED")
        return state

    def test_canceled_retry_rechecks_late_payment_without_a_second_charge(self):
        state = self.cancel_fixture()
        with patch("montek.square_terminal._request", side_effect=[{"checkout": self.remote("COMPLETED")},
                {"payment": self.payment()}]) as network:
            response = self.square_checkout(state, retry="1")
        self.assertEqual(response.get_json()["attempt"]["status"], "COMPLETED")
        self.assertEqual([call.args[1] for call in network.call_args_list], ["GET", "GET"])
        self.assertEqual(len(self.snapshots()[0]), 1)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM square_payment_attempts").fetchone()[0], 1)

    def test_failed_canceled_retry_relocks_before_any_new_charge(self):
        state = self.cancel_fixture()
        with patch("montek.square_terminal._request", side_effect=SquareError()) as network:
            response = self.square_checkout(state, retry="1")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["attempt"]["status"], "VERIFYING")
        self.assertEqual(network.call_args.args[1], "GET")
        self.assertEqual(self.add(state=state).status_code, 422)
        self.assertEqual(self.complete().get_json()["attempt"]["status"], "COMPLETED")

    def test_confirmed_canceled_retry_checks_old_request_before_creating_new_intent(self):
        state = self.cancel_fixture()
        old = self.attempt()
        def remote_request(config, method, path, body=None):
            if method == "GET":
                return {"checkout": self.remote("CANCELED", attempt=old)}
            return {"checkout": self.remote("PENDING", id="CHECKOUT_NEW")}
        with patch("montek.square_terminal._request", side_effect=remote_request) as network:
            response = self.square_checkout(state, retry="1")
        self.assertEqual(response.get_json()["attempt"]["status"], "PENDING")
        self.assertEqual(response.get_json()["attempt"]["id"], 2)
        self.assertEqual([call.args[1] for call in network.call_args_list], ["GET", "POST"])
        self.assertEqual(self.add(state=state).status_code, 422)

    def test_old_canceled_payment_can_complete_while_new_cart_is_waiting(self):
        state = self.cancel_fixture()
        old = self.attempt()
        new_state = self.add(state=state).get_json()
        with patch("montek.square_terminal._request", side_effect=lambda *args: {"checkout": self.remote("PENDING", id="CHECKOUT_NEW")}):
            self.assertEqual(self.square_checkout(new_state).get_json()["attempt"]["id"], 2)
        newer = self.attempt()
        remote = self.remote("COMPLETED", attempt=old)
        payment = self.payment(reference_id=old["reference_id"], amount_money=remote["amount_money"], total_money=remote["amount_money"])
        with patch("montek.square_terminal._request", side_effect=[{"checkout": remote}, {"payment": payment}]):
            response = self.post("/square/checkout/1/refresh")
        self.assertEqual(response.get_json()["attempt"]["status"], "COMPLETED")
        self.assertEqual(self.attempt(), newer)
        current = self.state()
        self.assertEqual(current["checkout_key"], new_state["checkout_key"])
        self.assertEqual(current["items"], new_state["items"])
        self.assertEqual(current["square_attempt"]["id"], 2)
        self.assertEqual(self.add(state=current).status_code, 422)
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_another_browser_cannot_access_or_cancel_attempt_and_terminal_is_exclusive(self):
        self.pending()
        other = self.app.test_client()
        self.assertIsNone(other.get("/square/checkout/current").get_json()["attempt"])
        self.assertEqual(self.post("/square/checkout/1/refresh", client=other).status_code, 404)
        self.assertEqual(self.post("/square/checkout/1/cancel", client=other).status_code, 404)
        state = self.add(client=other).get_json()
        response = self.post("/square/checkout", {"revision": str(state["revision"]), "checkout_key": state["checkout_key"]}, client=other)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("attempt", response.get_json())

    def test_expired_csrf_and_oversized_identifiers_cannot_send_requests(self):
        with patch("montek.square_terminal._request") as network:
            self.assertEqual(self.client.post("/square/checkout", data={"checkout_key": "a" * 32}).status_code, 400)
            self.assertEqual(self.post("/square/checkout", {"checkout_key": "a" * 33}).status_code, 409)
            self.assertEqual(self.post("/square/checkout/999999999999999999999/refresh").status_code, 404)
            network.assert_not_called()

    def test_pending_cart_tax_settings_changes_do_not_rotate_frozen_token(self):
        state, _, _ = self.pending()
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='6' WHERE key='tps'")
            get_db().commit()
        after = self.state()
        self.assertEqual(after["checkout_key"], state["checkout_key"])
        self.assertEqual(after["revision"], state["revision"])
        self.assertEqual(after["total"], state["total"])
        self.assertEqual(self.complete().status_code, 200)
        self.assertEqual(self.snapshots()[0][0]["total"], state["total"])

    def test_manual_checkout_after_tax_change_cannot_rotate_pending_cart_or_resell_paid_items(self):
        state, _, _ = self.pending()
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='6' WHERE key='tps'")
            get_db().commit()
        for method in ('card', 'cash'):
            with self.subTest(method=method):
                response = self.checkout(state, method=method, cash_mode='amount', cash_received='20')
                self.assertEqual(response.status_code, 422)
                frozen = self.state()
                for field in ('checkout_key', 'revision', 'items', 'total'):
                    self.assertEqual(frozen[field], state[field], field)
                self.assertEqual(self.snapshots()[0], [])
        self.assertEqual(self.complete().status_code, 200)
        self.assertEqual(self.state()['items'], [])
        invoices, _ = self.snapshots()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0]['total'], state['total'])

    def test_paid_invoice_keeps_frozen_catalogue_names_prices_and_shop(self):
        state, _, _ = self.pending()
        with self.app.app_context():
            get_db().execute("UPDATE price_products SET name='New name',price=99999 WHERE id=1")
            get_db().execute("UPDATE settings SET value='New workshop' WHERE key='shop'")
            get_db().commit()
        self.assertEqual(self.complete().status_code, 200)
        invoices, items = self.snapshots()
        self.assertEqual(items[0]["name"], state["items"][0]["name"])
        self.assertEqual(items[0]["unit_price"], state["items"][0]["unit_price"])
        self.assertNotEqual(invoices[0]["shop_name"], "New workshop")

    def test_stale_pending_response_cannot_downgrade_a_completed_invoice(self):
        self.pending()
        old = self.attempt()
        remote = self.remote("PENDING")
        self.assertEqual(self.complete().status_code, 200)
        with self.app.test_request_context("/square/checkout/1/refresh"):
            result = _apply_checkout(old, remote, self.config)
            self.assertEqual(result["status"], "COMPLETED")
            self.assertIsNotNone(result["invoice_id"])
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_late_verified_payment_preserves_a_new_cart_if_an_external_restore_changed_it(self):
        state, _, _ = self.pending()
        with self.app.app_context():
            # Simulate recovery outside ordinary UI: normal cart mutation is
            # blocked. A late paid confirmation must not destroy the new draft.
            get_db().execute("UPDATE shopping_carts SET checkout_key=?,revision=revision+1", ("b" * 32,))
            get_db().commit()
        self.assertEqual(self.complete().status_code, 200)
        after = self.state()
        self.assertEqual(after["checkout_key"], "b" * 32)
        self.assertEqual(after["items"], state["items"])
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_concurrent_completed_reconciliation_creates_only_one_invoice(self):
        self.pending()
        with self.client.session_transaction() as saved:
            saved_session = dict(saved)
        clients = [self.app.test_client(), self.app.test_client()]
        for client in clients:
            with client.session_transaction() as saved:
                saved.update(saved_session)
        gate = threading.Barrier(2)
        remote = self.remote("COMPLETED")
        payment = self.payment()
        def capture(config, method, path, body=None):
            if path.startswith("/v2/payments/"):
                gate.wait(timeout=10)
                return {"payment": payment}
            return {"checkout": remote}
        def submit(client):
            return self.post("/square/checkout/1/refresh", client=client)
        with patch("montek.square_terminal._request", side_effect=capture), ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(submit, clients))
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.assertEqual([response.get_json()["attempt"]["status"] for response in responses], ["COMPLETED", "COMPLETED"])
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_concurrent_checkout_retries_share_intent_and_idempotency_key(self):
        state = self.add().get_json()
        with self.client.session_transaction() as saved:
            saved_session = dict(saved)
        clients = [self.app.test_client(), self.app.test_client()]
        for client in clients:
            with client.session_transaction() as saved:
                saved.update(saved_session)
        gate = threading.Barrier(2)
        bodies = []
        def capture(config, method, path, body):
            bodies.append(copy.deepcopy(body))
            gate.wait(timeout=10)
            return {"checkout": self.remote()}
        def submit(client):
            return self.post("/square/checkout", {"revision": str(state["revision"]), "checkout_key": state["checkout_key"]}, client=client)
        with patch("montek.square_terminal._request", side_effect=capture), ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(submit, clients))
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.assertEqual(bodies[0], bodies[1])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM square_payment_attempts").fetchone()[0], 1)

    def test_transport_checks_tls_fixed_host_version_and_denies_redirects(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'{"locations":[]}'
        with patch("montek.square_terminal.build_opener", return_value=opener) as build:
            self.assertEqual(_request(self.config, "GET", "/v2/locations"), {"locations": []})
        outgoing = opener.open.call_args.args[0]
        self.assertEqual(outgoing.full_url, "https://connect.squareupsandbox.com/v2/locations")
        self.assertEqual(outgoing.get_header("Square-version"), API_VERSION)
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 12)
        self.assertTrue(any(isinstance(handler, NoRedirect) for handler in build.call_args.args))
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://wrong.test"))
        with self.assertRaises(SquareError):
            _request(self.config, "GET", "https://wrong.test/v2/locations")

    def test_transport_never_returns_detailed_remote_errors_or_oversized_json(self):
        from urllib.error import HTTPError
        opener = MagicMock()
        opener.open.side_effect = HTTPError("https://connect.squareupsandbox.com/v2/locations", 401,
                                            "FAKE-SECRET-ERROR", {}, None)
        with patch("montek.square_terminal.build_opener", return_value=opener), self.assertRaises(SquareError) as caught:
            _request(self.config, "GET", "/v2/locations")
        self.assertNotIn("FAKE-SECRET", str(caught.exception))
        self.assertTrue(caught.exception.definitive)
        opener.open.side_effect = None
        opener.open.return_value.__enter__.return_value.read.return_value = b"x" * (2 * 1024 * 1024 + 1)
        with patch("montek.square_terminal.build_opener", return_value=opener), self.assertRaises(SquareError):
            _request(self.config, "GET", "/v2/locations")

    def test_malformed_or_oversized_private_config_fails_closed(self):
        with self.app.app_context():
            path = settings_path()
            for content in ("[]", "null", "{}", "x" * 16385):
                path.write_text(content)
                with self.assertRaises(ValueError):
                    read_settings()


class SquarePermissionsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = auth_fixtures.AccountTests()
        self.fixture.setUp()
        self.fixture.bootstrap()
        self.tech = self.fixture.member()

    def tearDown(self):
        self.fixture.tearDown()

    def test_technician_and_unauthenticated_customer_cannot_use_square(self):
        paths = ("/square", "/square/locations", "/square/test-device", "/square/pair", "/square/checkout", "/square/checkout/1/refresh", "/square/checkout/1/cancel")
        with patch("montek.square_terminal._request") as network:
            for path in paths:
                with self.subTest(path=path):
                    response = self.fixture.post(path, client=self.tech)
                    self.assertEqual(response.status_code, 403)
            self.assertEqual(self.tech.get("/square").status_code, 403)
            self.assertEqual(self.tech.get("/square/checkout/current").status_code, 403)
            anonymous = self.fixture.app.test_client()
            self.assertEqual(anonymous.get("/square/checkout/current").status_code, 401)
            network.assert_not_called()
