import copy
import tempfile
import unittest
from pathlib import Path

from montek import create_app
from montek.backup import export_data, restore_data
from montek.db import get_db, initialize
from montek.services import create_repair


class SalesUpgradeBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "sales-backup-test",
            "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
            "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")})
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]
        with self.app.app_context():
            get_db().execute("INSERT INTO price_products(name,sku,price,created_at) VALUES('Câble','USB-C',1495,'2026-10-11')")
            get_db().commit()

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, fields):
        return self.client.post(path, data={"csrf_token": self.csrf, **fields})

    def invoice(self):
        state = self.client.get("/prices/cart").get_json()
        response = self.post("/prices/cart/add", {"revision": state["revision"], "product_id": 1, "quantity": 2})
        self.assertEqual(response.status_code, 200)
        state = self.client.get("/prices/cart").get_json()
        response = self.post("/prices/cart/checkout", {"revision": state["revision"],
            "checkout_key": state["checkout_key"], "payment_method": "cash", "customer_name": "Client fictif",
            "cash_mode": "counts", "cash_tender": '{"5000":1}'})
        self.assertEqual(response.status_code, 201)

    def test_upgrade_retired_status_preserves_data_and_records_once(self):
        with self.app.app_context():
            repair_id = create_repair({"client": "Fictif", "contact": "", "accessories": "", "model": "Téléphone", "problem": "Écran",
                "location": "A1", "due": "2030-01-01"})
            connection = get_db()
            connection.execute("UPDATE repairs SET status='En attente d’accord',diagnosis='Rapport conservé' WHERE id=?", (repair_id,))
            connection.commit()
            initialize()
            initialize()
            repair = connection.execute("SELECT * FROM repairs WHERE id=?", (repair_id,)).fetchone()
            self.assertEqual((repair["status"], repair["diagnosis"], repair["location"]), ("En réparation", "Rapport conservé", "A1"))
            self.assertEqual(connection.execute("SELECT count(*) FROM events WHERE description LIKE 'Mise à jour : En attente%' ").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 27)

    def test_invoice_backup_roundtrip_keeps_snapshots_and_clears_draft(self):
        self.invoice()
        state = self.client.get("/prices/cart").get_json()
        self.assertEqual(self.post("/prices/cart/add", {"revision": state["revision"], "product_id": 1}).status_code, 200)
        with self.app.app_context():
            payload = export_data()
            self.assertEqual(len(payload["tables"]["sales_invoices"]), 1)
            self.assertNotIn("shopping_carts", payload["tables"])
            restore_data(copy.deepcopy(payload))
            self.assertEqual(export_data()["tables"]["sales_invoices"], payload["tables"]["sales_invoices"])
            self.assertEqual(export_data()["tables"]["sales_invoice_items"], payload["tables"]["sales_invoice_items"])
            self.assertEqual(get_db().execute("SELECT count(*) FROM shopping_carts").fetchone()[0], 0)

    def test_tampered_invoice_rejected_without_replacing_existing_data(self):
        self.invoice()
        with self.app.app_context():
            payload = export_data()
            for table, field in (("sales_invoices", "total"), ("sales_invoice_items", "line_total")):
                changed = copy.deepcopy(payload)
                changed["tables"][table][0][field] += 1
                with self.assertRaises(ValueError):
                    restore_data(changed)
                self.assertEqual(export_data()["tables"]["sales_invoices"], payload["tables"]["sales_invoices"])

    def test_old_backup_without_sales_and_retired_status_is_accepted(self):
        with self.app.app_context():
            create_repair({"client": "Fictif", "contact": "", "accessories": "", "model": "Laptop", "problem": "Charge",
                "location": "B1", "due": "2030-01-01"})
            payload = export_data()
            payload["tables"].pop("sales_invoices")
            payload["tables"].pop("sales_invoice_items")
            payload["tables"]["repairs"][0]["status"] = "En attente d’accord"
            restore_data(payload)
            self.assertEqual(get_db().execute("SELECT status FROM repairs").fetchone()[0], "En réparation")
            self.assertEqual(get_db().execute("SELECT count(*) FROM sales_invoices").fetchone()[0], 0)
