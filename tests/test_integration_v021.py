import copy
import tempfile
import unittest
from pathlib import Path

from montek import create_app
from montek.backup import export_data, restore_data
from montek.db import get_db


class IntegrationV021Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"AUTH_REQUIRED":True,"SKIP_DEFAULT_ACCOUNTS":True,
            "SECRET_KEY":"integration-v021","DATABASE":str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/account/setup")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]

    def tearDown(self):
        self.temp.cleanup()

    def post(self,path,data,**kwargs):
        return self.client.post(path,data={"csrf_token":self.csrf,**data},**kwargs)

    def setup(self):
        response=self.post("/account/setup",{"name":"Admin fictif","username":"admin","email":"admin@example.test",
            "password":"temporary-password","password_confirm":"temporary-password"})
        self.assertEqual(response.status_code,302)
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]

    def invoice(self,payment_method="cash"):
        self.setup()
        with self.app.app_context():
            get_db().execute("INSERT INTO price_products(name,price,created_at) VALUES('Câble fictif',1495,'2026-10-11')")
            get_db().commit()
        state=self.client.get("/prices/cart").get_json()
        self.assertEqual(self.post("/prices/cart/add",{"revision":state["revision"],"product_id":1}).status_code,200)
        state=self.client.get("/prices/cart").get_json()
        result=self.post("/prices/cart/checkout",{"revision":state["revision"],"checkout_key":state["checkout_key"],
            "payment_method":payment_method,"cash_mode":"counts","cash_tender":'{"2000":1}'})
        self.assertEqual(result.status_code,201)
        return result.get_json()["invoice_url"]

    def test_private_proxy_cannot_create_first_admin(self):
        response=self.post("/account/setup",{"name":"Remote","username":"remote","email":"remote@example.test",
            "password":"temporary-password","password_confirm":"temporary-password"},
            environ_overrides={"montek.private_proxy":True,"REMOTE_ADDR":"127.0.0.1"})
        self.assertEqual(response.status_code,403)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0],0)
        self.setup()

    def test_cash_receipt_contains_change_without_bill_counts(self):
        url=self.invoice()
        html=self.client.get(url).get_data(as_text=True)
        self.assertIn("Monnaie rendue",html)
        self.assertNotIn("Billets rendus",html)
        self.assertNotIn("Pièces rendues",html)
        self.assertNotIn("sales-document-cash-return",html)

    def test_old_business_backup_gets_manual_provider_defaults(self):
        self.invoice()
        with self.app.app_context():
            old=export_data()
            for record in old["tables"]["sales_invoices"]:
                for field in ("provider","square_checkout_id","square_payment_ids","square_environment"):
                    record.pop(field)
            restore_data(copy.deepcopy(old))
            record=dict(get_db().execute("SELECT * FROM sales_invoices").fetchone())
            self.assertEqual((record["provider"],record["square_checkout_id"],record["square_payment_ids"],record["square_environment"]),
                             ("manual","","[]",""))

    def test_invalid_provider_metadata_backup_leaves_invoice_intact(self):
        self.invoice()
        with self.app.app_context():
            original=export_data()
            for field,value in (("provider","unknown"),("square_payment_ids",'["unverified"]'),
                                ("square_environment","production"),("square_checkout_id","unverified")):
                edited=copy.deepcopy(original)
                edited["tables"]["sales_invoices"][0][field]=value
                with self.assertRaises(ValueError):
                    restore_data(edited)
                self.assertEqual(export_data()["tables"]["sales_invoices"],original["tables"]["sales_invoices"])

    def test_square_invoice_backup_keeps_text_identifiers_and_test_environment(self):
        self.invoice(payment_method="card")
        with self.app.app_context():
            connection=get_db()
            connection.execute("UPDATE sales_invoices SET provider='square',square_checkout_id='CHECKOUT_TEST',square_payment_ids='[\"PAYMENT_TEST\"]',square_environment='sandbox'")
            connection.commit()
            original=export_data()
            restore_data(copy.deepcopy(original))
            self.assertEqual(export_data()["tables"]["sales_invoices"],original["tables"]["sales_invoices"])
