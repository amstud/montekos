"""CAD cash tender, rounded payable and durable invoice change with fake data."""
import copy
import json
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import test_sales_v019 as fixtures
from montek.backup import export_data, restore_data
from montek.cash import DENOMINATIONS, MAX_CASH, cash_snapshot, change_breakdown, round_cash, validate_cash_snapshot
from montek.db import get_db
from montek.sales import init_sales_schema, validate_invoice_records


class CashArithmeticTests(unittest.TestCase):
    def test_every_final_cent_rounds_to_nearest_nickel(self):
        self.assertEqual([round_cash(100 + value) for value in range(10)],
                         [100, 100, 100, 105, 105, 105, 105, 105, 110, 110])
        for bad in (True, 1.0, "100", -1, MAX_CASH + 1, None):
            with self.assertRaises(ValueError):
                round_cash(bad)
        self.assertEqual(round_cash(MAX_CASH), MAX_CASH)

    def test_change_is_exact_and_uses_fewest_canadian_pieces(self):
        self.assertEqual(change_breakdown(1835), [
            {"value": 1000, "count": 1, "kind": "bill"},
            {"value": 500, "count": 1, "kind": "bill"},
            {"value": 200, "count": 1, "kind": "coin"},
            {"value": 100, "count": 1, "kind": "coin"},
            {"value": 25, "count": 1, "kind": "coin"},
            {"value": 10, "count": 1, "kind": "coin"}])
        best = [0] + [100000] * 2000
        for index in range(1, 2001):
            best[index] = 1 + min(best[index - value // 5] for value in DENOMINATIONS if value // 5 <= index)
            parts = change_breakdown(index * 5)
            self.assertEqual(sum(part["value"] * part["count"] for part in parts), index * 5)
            self.assertEqual(sum(part["count"] for part in parts), best[index])
        self.assertEqual(change_breakdown(0), [])
        for bad in (1, 3, -5, True, MAX_CASH + 5):
            with self.assertRaises(ValueError):
                change_breakdown(bad)

    def test_counts_normalize_and_ignore_zero_denominations(self):
        snapshot = cash_snapshot(5163, "counts", '{"2000":1,"5000":1,"5":0}')
        self.assertEqual(snapshot, {"cash_payable": 5165, "cash_received": 7000,
                                    "cash_change": 1835, "cash_tender": '{"5000":1,"2000":1}'})
        self.assertEqual(cash_snapshot(0, "counts", '{}')["cash_change"], 0)

    def test_manual_amount_is_exact_bounded_and_accepts_french_input(self):
        snapshot = cash_snapshot(5163, "amount", received="70,00")
        self.assertEqual((snapshot["cash_payable"], snapshot["cash_received"], snapshot["cash_change"], snapshot["cash_tender"]),
                         (5165, 7000, 1835, ""))
        self.assertEqual(cash_snapshot(0, "amount", received="0")["cash_received"], 0)
        self.assertEqual(cash_snapshot(MAX_CASH, "amount", received="10000000000.00")["cash_change"], 0)
        for bad in ("", "70.001", "70.01", "NaN", "Infinity", "1e1000000", "-5", "10000000000.05", "9" * 31):
            with self.assertRaises(ValueError, msg=bad):
                cash_snapshot(5163, "amount", received=bad)

    def test_malformed_tender_and_counts_cannot_bypass_validation(self):
        for text in ('', '[]', 'null', 'true', '{"5000":true}', '{"5000":1.0}',
                     '{"5000":-1}', '{"5000":1000}', '{"5000":"1"}', '{"5000":null}',
                     '{"1":100}', '{"010000":1}', '{"5000":1,"5000":1}',
                     '{"5000":1,"2000":{}}', '[' * 600 + ']' * 600, 'x' * 1001):
            with self.assertRaises(ValueError, msg=text[:100]):
                cash_snapshot(0, "counts", text)
        with self.assertRaises(ValueError):
            cash_snapshot(100, "unknown", '{}')
        with self.assertRaises(ValueError):
            cash_snapshot(5163, "counts", '{"5000":1}')


class CashCheckoutTests(fixtures._SalesFixture):
    def fixed_total(self, cents=5163):
        with self.app.app_context():
            connection = get_db()
            connection.execute("UPDATE price_products SET price=? WHERE id=1", (cents,))
            connection.execute("UPDATE settings SET value='0' WHERE key IN ('tps','tvq')")
            connection.commit()
        return self.add().get_json()

    def cash_checkout(self, state=None, mode="counts", tender='{"5000":1,"2000":1}', received="", **extra):
        return self.checkout(state, method="cash", cash_mode=mode, cash_tender=tender,
                             cash_received=received, **extra)

    def test_state_includes_cash_payable_without_changing_fiscal_totals(self):
        state = self.add().get_json()
        self.assertEqual((state["subtotal"], state["tps"], state["tvq"], state["total"]), (1495, 75, 149, 1719))
        self.assertEqual((state["cash_payable"], state["cash_rounding"]), (1720, 1))
        self.assertEqual(state["cash_denominations"], list(DENOMINATIONS))

    def test_bill_counts_checkout_persists_tax_total_tender_and_change(self):
        state = self.fixed_total()
        response = self.cash_checkout(state, cash_payable="1", cash_change="999", total="1", received="999")
        self.assertEqual(response.status_code, 201)
        amounts = response.get_json()["cash_amounts"]
        self.assertEqual((amounts["payable"], amounts["received"], amounts["change"], amounts["rounding"]), (5165, 7000, 1835, 2))
        self.assertEqual(sum(part["value"] * part["count"] for part in amounts["breakdown"]), 1835)
        invoices, items = self.snapshots()
        self.assertEqual((invoices[0]["total"], invoices[0]["tps"], invoices[0]["tvq"]), (5163, 0, 0))
        self.assertEqual(invoices[0]["cash_tender"], '{"5000":1,"2000":1}')
        validate_invoice_records(invoices, items)
        self.assertEqual(self.state()["items"], [])

    def test_manual_tender_and_exact_change_zero_are_valid(self):
        state = self.fixed_total()
        response = self.cash_checkout(state, mode="amount", received="51,65", tender="malformed ignored")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["cash_amounts"]["breakdown"], [])
        invoice = self.snapshots()[0][0]
        self.assertEqual((invoice["cash_tender"], invoice["cash_received"], invoice["cash_change"]), ("", 5165, 0))

    def test_underpayment_and_bad_tender_leave_cart_and_invoices_intact(self):
        state = self.fixed_total()
        attempts = [self.checkout(state, method="cash"),
                    self.cash_checkout(state, tender='{"5000":1}'),
                    self.cash_checkout(state, tender='{"5000":true}'),
                    self.cash_checkout(state, mode="amount", received="51.60"),
                    self.cash_checkout(state, mode="amount", received="51.63"),
                    self.cash_checkout(state, mode="amount", received="10000000000.05")]
        for response in attempts:
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.state(), state)

    def test_card_ignores_cash_fields_and_does_not_round_total(self):
        state = self.fixed_total()
        response = self.checkout(state, cash_mode="counts", cash_tender='{"5000":true}',
                                 cash_received="NaN", cash_payable="999")
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.get_json()["cash_amounts"])
        invoice = self.snapshots()[0][0]
        self.assertEqual(invoice["total"], 5163)
        self.assertEqual([invoice[name] for name in ("cash_payable", "cash_received", "cash_change")], [None, None, None])
        self.assertEqual(invoice["cash_tender"], "")
        validate_invoice_records(*self.snapshots())

    def test_duplicate_cash_checkout_uses_original_tender_and_keeps_new_cart(self):
        state = self.fixed_total()
        first = self.cash_checkout(state)
        fresh = self.add(2).get_json()
        retry = self.cash_checkout(state, mode="amount", received="0")
        self.assertEqual((first.status_code, retry.status_code), (201, 200))
        self.assertEqual(first.get_json(), retry.get_json())
        self.assertEqual(self.state(), fresh)
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_cash_checkout_rounds_only_after_existing_taxes(self):
        state = self.add().get_json()
        response = self.cash_checkout(state, mode="amount", received="20")
        self.assertEqual(response.status_code, 201)
        invoice = self.snapshots()[0][0]
        self.assertEqual((invoice["tps"], invoice["tvq"], invoice["total"], invoice["cash_payable"]), (75, 149, 1719, 1720))
        self.assertEqual(invoice["cash_change"], 280)

    def test_zero_cash_invoice_requires_valid_explicit_tender(self):
        state = self.add(3).get_json()
        self.assertEqual(self.checkout(state, method="cash").status_code, 422)
        response = self.cash_checkout(state, mode="amount", received="0")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["cash_amounts"], {"payable": 0, "received": 0, "change": 0, "rounding": 0, "breakdown": []})

    def test_concurrent_cash_checkout_returns_one_identical_snapshot(self):
        state = self.fixed_total()
        with self.client.session_transaction() as saved:
            session_values = dict(saved)
        clients = [self.app.test_client(), self.app.test_client()]
        for client in clients:
            with client.session_transaction() as saved:
                saved.update(session_values)
        barrier = threading.Barrier(2)
        def checkout(index):
            barrier.wait(timeout=5)
            response = self.checkout(state, client=clients[index], method="cash", cash_mode="counts", cash_tender='{"5000":1,"2000":1}')
            return response.status_code, response.get_json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(checkout, range(2)))
        self.assertEqual(sorted(response[0] for response in responses), [200, 201])
        self.assertEqual(responses[0][1], responses[1][1])
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_snapshot_validation_rejects_cash_tampering_and_partial_legacy_fields(self):
        self.fixed_total()
        self.cash_checkout()
        invoices, items = self.snapshots()
        for field, value in (("cash_payable", 5163), ("cash_received", 7001), ("cash_change", 1800),
                             ("cash_received", True), ("cash_tender", '{"5000":1}'),
                             ("cash_tender", '{"2000":1,"5000":1}'), ("cash_tender", '{"5000":true}'),
                             ("cash_tender", None), ("cash_change", None), ("payment_method", "card")):
            edited = copy.deepcopy(invoices)
            edited[0][field] = value
            with self.assertRaises(ValueError, msg=field):
                validate_invoice_records(edited, items)
        legacy = copy.deepcopy(invoices)
        for name in ("cash_payable", "cash_received", "cash_change"):
            legacy[0][name] = None
        legacy[0]["cash_tender"] = ""
        validate_invoice_records(legacy, items)
        validate_cash_snapshot({"payment_method": "card", "total": 100})

    def test_json_backup_roundtrip_preserves_cash_details(self):
        self.fixed_total()
        self.cash_checkout()
        before = self.snapshots()
        with self.app.app_context():
            exported = export_data()
            restored = json.loads(json.dumps(exported))
            restore_data(restored)
        self.assertEqual(self.snapshots(), before)

    def test_migration_retains_v19_cash_history_without_inventing_tender(self):
        self.add()
        self.checkout()
        invoices, _ = self.snapshots()
        old_invoice = {key: value for key, value in invoices[0].items() if not key.startswith("cash_")}
        old_invoice["payment_method"] = "cash"
        schema = Path(__file__).parents[1].joinpath("montek", "sales_schema.sql").read_text(encoding="utf-8")
        schema = schema.replace("    tvq_rate TEXT NOT NULL,\n    cash_payable INTEGER CHECK(cash_payable BETWEEN 0 AND 1000000000000),\n    cash_received INTEGER CHECK(cash_received BETWEEN 0 AND 1000000000000),\n    cash_change INTEGER CHECK(cash_change BETWEEN 0 AND 1000000000000),\n    cash_tender TEXT NOT NULL DEFAULT ''", "    tvq_rate TEXT NOT NULL")
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript(schema)
        names = list(old_invoice)
        connection.execute(f"INSERT INTO sales_invoices({','.join(names)}) VALUES({','.join('?' for _ in names)})",
                           [old_invoice[name] for name in names])
        connection.commit()
        init_sales_schema(connection)
        init_sales_schema(connection)
        migrated = dict(connection.execute("SELECT * FROM sales_invoices").fetchone())
        self.assertEqual({key: migrated[key] for key in old_invoice}, old_invoice)
        self.assertEqual([migrated[name] for name in ("cash_payable", "cash_received", "cash_change", "cash_tender")], [None, None, None, ""])
        validate_cash_snapshot(migrated)
        connection.close()


if __name__ == "__main__":
    unittest.main()
