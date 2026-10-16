"""Retail totals, durable snapshots and concurrent cart isolation with fake data."""
import copy
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from montek import create_app
from montek.db import get_db
from montek.sales import validate_invoice_records


class _SalesFixture(unittest.TestCase):
    auth_required = False

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.app = create_app({"TESTING": True, "AUTH_REQUIRED": self.auth_required,
                               "SKIP_DEFAULT_ACCOUNTS": True, "SECRET_KEY": "sales-temporary-test",
                               "DATABASE": str(root / "test.sqlite"), "UPLOAD_FOLDER": str(root / "photos")})
        self.client = self.app.test_client()
        self.client.get("/account/setup" if self.auth_required else "/prices/cart")
        with self.app.app_context():
            connection = get_db()
            connection.executemany("INSERT INTO price_products(id,name,category,sku,price,created_at) VALUES(?,?,?,?,?,?)",
                                   [(1, "Câble USB-C", "Câbles", "USB-C", 1495, "2026-10-11T12:00:00-04:00"),
                                    (2, "Chargeur", "Chargeurs", "C20", 2995, "2026-10-11T12:00:00-04:00"),
                                    (3, "Article gratuit", "", "", 0, "2026-10-11T12:00:00-04:00")])
            connection.commit()

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, data=None, client=None):
        client = client or self.client
        with client.session_transaction() as saved:
            token = saved["csrf_token"]
        return client.post(path, data={**(data or {}), "csrf_token": token})

    def state(self, client=None):
        response = (client or self.client).get("/prices/cart")
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def add(self, product_id=1, quantity=1, state=None, client=None, **extra):
        state = state or self.state(client)
        return self.post("/prices/cart/add", {"product_id": str(product_id), "quantity": str(quantity),
                                             "revision": str(state["revision"]), **extra}, client)

    def adjust(self, kind="none", value="0", fee="0", label="", state=None):
        state = state or self.state()
        return self.post("/prices/cart/adjust", {"discount_type": kind, "discount_value": value,
                                                "fee_value": fee, "fee_label": label, "revision": str(state["revision"])})

    def checkout(self, state=None, client=None, method="card", **extra):
        state = state or self.state(client)
        return self.post("/prices/cart/checkout", {"revision": str(state["revision"]),
                                                   "checkout_key": state["checkout_key"], "payment_method": method, **extra}, client)

    def snapshots(self):
        with self.app.app_context():
            return ([dict(row) for row in get_db().execute("SELECT * FROM sales_invoices ORDER BY id")],
                    [dict(row) for row in get_db().execute("SELECT * FROM sales_invoice_items ORDER BY id")])


class SalesTests(_SalesFixture):
    def test_tax_rounding_is_aggregate_independent_and_server_owned(self):
        state = self.add(quantity=2, unit_price="1", subtotal="1", tps="0", total="1").get_json()
        self.assertEqual(state["subtotal"], 2990)
        self.assertEqual((state["tps"], state["tvq"], state["total"]), (150, 298, 3438))
        state = self.add(2, state=state).get_json()
        self.assertEqual((state["subtotal"], state["tps"], state["tvq"], state["total"]), (5985, 299, 597, 6881))
        self.assertEqual(state["tps_rate"], "5")
        self.assertEqual(state["tvq_rate"], "9.975")

    def test_fixed_discount_and_taxable_fee_with_french_decimal_separator(self):
        self.add(quantity=2)
        response = self.adjust("fixed", "5,00", "2,50", "Installation")
        self.assertEqual(response.status_code, 200)
        state = response.get_json()
        self.assertEqual((state["subtotal"], state["discount"], state["fee"], state["taxable"]), (2990, 500, 250, 2740))
        self.assertEqual((state["tps"], state["tvq"], state["total"]), (137, 273, 3150))
        self.assertEqual((state["discount_value"], state["fee_value"]), ("5.00", "2.50"))
        self.assertEqual(self.checkout(method="cash", customer_name="Client test", cash_mode="counts", cash_tender='{"10000":1}').status_code, 201)
        invoices, items = self.snapshots()
        validate_invoice_records(invoices, items)
        self.assertEqual((invoices[0]["payment_method"], invoices[0]["fee_label"], invoices[0]["customer_name"]),
                         ("cash", "Installation", "Client test"))
        self.assertEqual(invoices[0]["total"], 3150)

    def test_clearing_optional_amount_fields_removes_existing_adjustments(self):
        self.add()
        self.adjust("fixed", "2", "1")
        response = self.adjust("fixed", "", "")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.get_json()["discount"], response.get_json()["fee"], response.get_json()["total"]), (0, 0, 1719))

    def test_percent_discount_and_full_discount_keep_fee_taxable(self):
        self.add()
        state = self.adjust("percent", "10").get_json()
        self.assertEqual((state["discount"], state["taxable"], state["tps"], state["tvq"], state["total"]), (150, 1345, 67, 134, 1546))
        state = self.adjust("percent", "100", "2").get_json()
        self.assertEqual((state["discount"], state["taxable"], state["total"]), (1495, 200, 230))

    def test_reducing_items_reduces_fixed_discount_and_can_empty_cart(self):
        self.add(quantity=2)
        self.adjust("fixed", "20")
        state = self.state()
        response = self.post("/prices/cart/item", {"product_id": "1", "quantity": "1", "revision": str(state["revision"])})
        state = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual((state["subtotal"], state["discount"], state["discount_value"]), (1495, 1495, "14.95"))
        response = self.post("/prices/cart/item", {"product_id": "1", "quantity": "0", "revision": str(state["revision"])})
        state = response.get_json()
        self.assertEqual((state["items"], state["discount"], state["total"]), ([], 0, 0))
        self.assertEqual(self.checkout(state).status_code, 422)

    def test_snapshot_prices_and_labels_survive_edits_and_deletion(self):
        state = self.add().get_json()
        with self.app.app_context():
            get_db().execute("UPDATE price_products SET name='Nouveau nom',sku='NOUVEAU',price=5000 WHERE id=1")
            get_db().commit()
        state = self.add(state=state).get_json()
        self.assertEqual((state["items"][0]["name"], state["items"][0]["unit_price"], state["subtotal"]), ("Câble USB-C", 1495, 2990))
        self.assertEqual(self.checkout(state).status_code, 201)
        with self.app.app_context():
            get_db().execute("DELETE FROM price_products WHERE id=1")
            get_db().execute("UPDATE settings SET value='Nouveau magasin' WHERE key='shop'")
            get_db().execute("UPDATE settings SET value='8' WHERE key='tps'")
            get_db().commit()
        invoices, items = self.snapshots()
        self.assertEqual((items[0]["name"], items[0]["sku"], items[0]["unit_price"], items[0]["product_id"]), ("Câble USB-C", "USB-C", 1495, None))
        self.assertEqual((invoices[0]["shop_name"], invoices[0]["tps_rate"], invoices[0]["total"]), ("Montek Solution", "5", 3438))
        validate_invoice_records(invoices, items)

    def test_deleted_catalogue_item_still_has_server_snapshot_at_checkout(self):
        state = self.add().get_json()
        with self.app.app_context():
            get_db().execute("DELETE FROM price_products WHERE id=1")
            get_db().commit()
        self.assertEqual(self.checkout(state).status_code, 201)
        invoices, items = self.snapshots()
        self.assertIsNone(items[0]["product_id"])
        self.assertEqual(items[0]["line_total"], 1495)
        validate_invoice_records(invoices, items)

    def test_checkout_is_idempotent_and_does_not_erase_new_cart(self):
        state = self.add().get_json()
        first = self.checkout(state)
        self.assertEqual(first.status_code, 201)
        new_cart = self.add(2).get_json()
        retried = self.checkout(state)
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.get_json(), first.get_json())
        self.assertEqual(self.state(), new_cart)
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_stale_mutations_and_checkout_return_current_state(self):
        initial = self.state()
        changed = self.add(state=initial).get_json()
        for path, data in (("/prices/cart/add", {"product_id": "2"}),
                           ("/prices/cart/item", {"product_id": "1", "quantity": "2"}),
                           ("/prices/cart/adjust", {"discount_type": "percent", "discount_value": "10"}),
                           ("/prices/cart/checkout", {"checkout_key": initial["checkout_key"], "payment_method": "cash"})):
            response = self.post(path, {**data, "revision": str(initial["revision"])})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.get_json()["state"], changed)
        self.assertEqual(self.snapshots(), ([], []))

    def test_tax_change_during_checkout_requires_review_with_new_token(self):
        reviewed = self.add().get_json()
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='6' WHERE key='tps'")
            get_db().commit()
        rejected = self.checkout(reviewed)
        self.assertEqual(rejected.status_code, 409)
        fresh = rejected.get_json()["state"]
        self.assertEqual((fresh["tps_rate"], fresh["total"]), ("6", 1734))
        self.assertGreater(fresh["revision"], reviewed["revision"])
        self.assertNotEqual(fresh["checkout_key"], reviewed["checkout_key"])
        self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.checkout(fresh).status_code, 201)
        self.assertEqual(self.snapshots()[0][0]["total"], fresh["total"])

    def test_cart_read_refreshes_tax_change_and_invalidates_old_review(self):
        reviewed = self.add().get_json()
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='10' WHERE key='tvq'")
            get_db().commit()
        fresh = self.state()
        self.assertNotEqual(fresh["checkout_key"], reviewed["checkout_key"])
        self.assertEqual(fresh["tvq_rate"], "10")
        self.assertEqual(self.checkout(reviewed).status_code, 409)

    def test_cart_persists_on_server_and_isolates_browser_sessions(self):
        first = self.add().get_json()
        with self.client.session_transaction() as saved:
            values = dict(saved)
            self.assertNotIn("items", values)
        second = self.app.test_client()
        self.assertEqual(self.state(second)["items"], [])
        self.add(2, client=second)
        self.assertEqual(self.state(), first)
        resumed = self.app.test_client()
        with resumed.session_transaction() as saved:
            saved.update(values)
        self.assertEqual(self.state(resumed), first)

    def test_quantity_id_and_adjustment_bounds_rollback_without_changes(self):
        state = self.add().get_json()
        for product, quantity in (("0", "1"), (str(2**63), "1"), ("1", "1000"), ("1", "-1"), ("1", "1.5"), ("1", "NaN"), ("999", "1")):
            response = self.post("/prices/cart/add", {"product_id": product, "quantity": quantity, "revision": str(state["revision"])})
            self.assertEqual(response.status_code, 422)
            self.assertEqual(self.state(), state)
        for kind, value, fee in (("fixed", "15", "0"), ("percent", "100.1", "0"), ("percent", "-1", "0"),
                                 ("fixed", "NaN", "0"), ("percent", "1e-99999999", "0"), ("mystery", "2", "0"),
                                 ("none", "0", "-1"), ("none", "0", "1000000.01")):
            response = self.adjust(kind, value, fee)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(self.state(), state)
        response = self.post("/prices/cart/add", {"product_id": "1", "quantity": "999", "revision": str(state["revision"])})
        self.assertEqual(response.status_code, 422)

    def test_cart_unique_product_cap_is_enforced(self):
        with self.app.app_context():
            connection = get_db()
            connection.executemany("INSERT INTO price_products(id,name,price,created_at) VALUES(?,?,1,?)",
                                   [(index, f"Produit {index}", "2026-10-11T12:00:00-04:00") for index in range(4, 45)])
            connection.commit()
        state = self.state()
        for index in range(4, 44):
            response = self.add(index, state=state)
            self.assertEqual(response.status_code, 200)
            state = response.get_json()
        self.assertEqual(self.add(44, state=state).status_code, 422)
        self.assertEqual(self.add(4, state=state).status_code, 200)

    def test_checkout_validates_method_customer_and_key(self):
        state = self.add().get_json()
        self.assertEqual(self.checkout(state, method="bank").status_code, 422)
        self.assertEqual(self.checkout(state, customer_name="x" * 161).status_code, 422)
        self.assertEqual(self.checkout(state, customer_name="A\nB").status_code, 422)
        response = self.post("/prices/cart/checkout", {"checkout_key": "../invalid", "revision": str(state["revision"]), "payment_method": "cash"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.snapshots(), ([], []))
        self.assertEqual(self.state(), state)

    def test_public_json_errors_follow_selected_interface_language(self):
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        response = self.checkout()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.get_json()["message"], "Add at least one item to the cart.")

    def test_free_product_can_generate_zero_invoice(self):
        state = self.add(3).get_json()
        self.assertEqual(state["total"], 0)
        self.assertEqual(self.checkout(state).status_code, 201)
        validate_invoice_records(*self.snapshots())

    def test_backup_snapshot_validator_detects_arithmetic_and_metadata_tampering(self):
        self.add()
        self.checkout()
        invoices, items = self.snapshots()
        validate_invoice_records(invoices, items)
        for field, value in (("total", 999), ("subtotal", 1500), ("tps", 0), ("payment_method", "unknown"),
                             ("tps_rate", "NaN"), ("discount_type", "unknown"), ("checkout_key", "not-a-key"),
                             ("created_at", "2026-10-11T12:00:00"), ("discount_value", "1e-9999999")):
            edited = copy.deepcopy(invoices)
            edited[0][field] = value
            with self.assertRaises(ValueError, msg=field):
                validate_invoice_records(edited, items)
        for field, value in (("quantity", True), ("quantity", 1000), ("line_total", 10), ("invoice_id", 99), ("name", "")):
            edited = copy.deepcopy(items)
            edited[0][field] = value
            with self.assertRaises(ValueError, msg=field):
                validate_invoice_records(invoices, edited)
        with self.assertRaises(ValueError):
            validate_invoice_records(invoices, [])
        with self.assertRaises(ValueError):
            validate_invoice_records(invoices + invoices, items)

    def _same_owner_clients(self, count=2):
        with self.client.session_transaction() as saved:
            values = dict(saved)
        result = []
        for _ in range(count):
            client = self.app.test_client()
            with client.session_transaction() as saved:
                saved.update(values)
            result.append(client)
        return result

    def test_concurrent_updates_only_one_stale_revision_can_commit(self):
        state = self.state()
        clients = self._same_owner_clients()
        barrier = threading.Barrier(2)
        def worker(index):
            barrier.wait(timeout=5)
            return self.add(index + 1, state=state, client=clients[index]).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(worker, range(2)))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(len(self.state()["items"]), 1)

    def test_concurrent_checkout_creates_one_invoice_only(self):
        state = self.add().get_json()
        clients = self._same_owner_clients()
        barrier = threading.Barrier(2)
        def worker(index):
            barrier.wait(timeout=5)
            response = self.checkout(state, client=clients[index])
            return response.status_code, response.get_json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(worker, range(2)))
        self.assertEqual(sorted(code for code, _ in responses), [200, 201])
        self.assertEqual(responses[0][1], responses[1][1])
        self.assertEqual(len(self.snapshots()[0]), 1)
        self.assertEqual(self.state()["items"], [])


class SalesPermissionTests(_SalesFixture):
    auth_required = True

    def bootstrap(self):
        response = self.post("/account/setup", {"name": "Administrateur test", "username": "testadmin",
                                                 "email": "admin@example.test", "password": "temporary-admin-pass",
                                                 "password_confirm": "temporary-admin-pass"})
        self.assertEqual(response.status_code, 302)

    def test_anonymous_and_technician_cannot_use_cart_or_read_invoices(self):
        response = self.client.get("/prices/cart")
        self.assertEqual(response.status_code, 401)
        self.assertIn("message", response.get_json())
        self.bootstrap()
        self.post("/accounts", {"name": "Technicien test", "username": "testtech", "email": "tech@example.test",
                                 "role": "technician", "password": "temporary-tech-pass"})
        technician = self.app.test_client()
        technician.get("/account/login")
        self.post("/account/login", {"identifier": "testtech", "password": "temporary-tech-pass"}, technician)
        for path in ("/prices/cart", "/prices/invoices", "/prices/invoices/1"):
            self.assertEqual(technician.get(path).status_code, 403)
        for path in ("/prices/cart/add", "/prices/cart/item", "/prices/cart/adjust", "/prices/cart/checkout"):
            response = self.post(path, {}, technician)
            self.assertEqual(response.status_code, 403)
            self.assertIn("message", response.get_json())
        self.assertEqual(self.state()["items"], [])

    def test_csrf_cannot_mutate_cart_or_checkout(self):
        self.bootstrap()
        state = self.add().get_json()
        for path in ("/prices/cart/add", "/prices/cart/item", "/prices/cart/adjust", "/prices/cart/checkout"):
            response = self.client.post(path, data={"product_id": "2", "revision": str(state["revision"]),
                                                   "checkout_key": state["checkout_key"], "payment_method": "card"})
            self.assertEqual(response.status_code, 400)
            self.assertIn("message", response.get_json())
        self.assertEqual(self.state(), state)
        self.assertEqual(self.snapshots(), ([], []))

    def test_account_owned_cart_survives_login_on_another_browser(self):
        self.bootstrap()
        state = self.add().get_json()
        another = self.app.test_client()
        another.get("/account/login")
        self.post("/account/login", {"identifier": "testadmin", "password": "temporary-admin-pass"}, another)
        self.assertEqual(self.state(another), state)
        self.checkout(state, client=another)
        invoices, _ = self.snapshots()
        self.assertEqual(invoices[0]["creator_name"], "Administrateur test")
        self.assertEqual(invoices[0]["owner_key"], "user:" + str(invoices[0]["creator_user_id"]))

    def test_other_admins_cart_is_isolated_and_cannot_reuse_checkout_key(self):
        self.bootstrap()
        reviewed = self.add().get_json()
        original = self.checkout(reviewed)
        self.assertEqual(original.status_code, 201)
        self.post("/accounts", {"name": "Second administrateur", "username": "secondadmin", "email": "other@example.test",
                                 "role": "admin", "password": "second-admin-pass"})
        another = self.app.test_client()
        another.get("/account/login")
        self.post("/account/login", {"identifier": "secondadmin", "password": "second-admin-pass"}, another)
        self.assertEqual(self.state(another)["items"], [])
        self.add(2, client=another)
        response = self.checkout(reviewed, client=another)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("invoice_url", response.get_json())
        self.assertEqual(self.state(another)["items"][0]["product_id"], 2)
        self.assertEqual(len(self.snapshots()[0]), 1)

    def test_creator_removal_does_not_remove_historical_seller_name(self):
        self.bootstrap()
        self.add()
        self.checkout()
        invoices, _ = self.snapshots()
        creator = invoices[0]["creator_user_id"]
        with self.app.app_context():
            get_db().execute("DELETE FROM users WHERE id=?", (creator,))
            get_db().commit()
        invoices, items = self.snapshots()
        self.assertIsNone(invoices[0]["creator_user_id"])
        self.assertEqual(invoices[0]["creator_name"], "Administrateur test")
        validate_invoice_records(invoices, items)

    def test_invoice_pages_render_saved_snapshot_without_mutation(self):
        self.bootstrap()
        self.add(quantity=2)
        self.adjust("percent", "10", "2", "Installation")
        response = self.checkout(customer_name="Client test")
        self.assertEqual(response.status_code, 201)
        path = response.get_json()["invoice_url"]
        snapshots = self.snapshots()
        listing = self.client.get("/prices/invoices")
        detail = self.client.get(path)
        self.assertEqual((listing.status_code, detail.status_code), (200, 200))
        self.assertIn("Câble USB-C".encode(), detail.data)
        self.assertIn(b"Client test", detail.data)
        self.assertEqual(self.snapshots(), snapshots)
        self.assertEqual(self.client.get("/prices/invoices/9223372036854775808").status_code, 404)
        self.assertEqual(self.client.get("/prices/invoices?page=2").status_code, 404)
        self.assertEqual(self.client.get("/prices/invoices?page=NaN").status_code, 404)


if __name__ == "__main__":
    unittest.main()
