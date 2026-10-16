from tests.photo_fixtures import device_photo
import copy
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from queue import Queue
from contextlib import closing

from montek import create_app
from montek.backup import export_data,restore_data
from montek.db import get_db,initialize,_migrate_orders
from montek.services import one,receive_order


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.app=create_app({"TESTING":True,"SECRET_KEY":"order-test","AUTH_REQUIRED":True,
            "DATABASE":str(self.root/"test.sqlite"),"UPLOAD_FOLDER":str(self.root/"photos")})
        with self.app.app_context():
            for account_id,role in ((1,"admin"),(2,"technician")):
                get_db().execute("""INSERT INTO users(id,name,username,password_hash,role,created_at,updated_at)
                    VALUES(?,?,?,'hash',?,'2026-10-11','2026-10-11')""",(account_id,role,role,role))
            get_db().commit()
        self.client=self.app.test_client()
        self.sign_in(1)
        self.post("/repairs/new",{"client":"Client test","model":"iPhone 14","problem":"Écran brisé",
            "location":"A1","due":"2030-01-01"})
        self.post("/stock",{"name":"Câble USB-C","sku":"USB-C","location":"A2","qty":"0","minimum":"2","cost":"4.50"})

    def tearDown(self):
        self.temp.cleanup()

    def sign_in(self,user_id):
        with self.client.session_transaction() as state:
            state.clear()
            state.update(user_id=user_id,auth_version=1,csrf_token="csrf")

    def post(self,path,data=None):
        data=dict(data or {})
        if path=="/repairs/new" and "photo" not in data:
            data["photo"]=device_photo()
        return self.client.post(path,data={"csrf_token":"csrf",**(data or {})})

    def order(self,**data):
        return self.post("/stock/order",{"kind":"stock","stock_mode":"existing","stock_id":"1","qty":"3",**data})

    def part(self,**data):
        return self.post("/stock/order",{"kind":"repair","part_name":"Écran iPhone 14","qty":"1","repair_id":"1",**data})

    def snapshot(self):
        with self.app.app_context():
            return {table:[dict(row) for row in get_db().execute(f"SELECT * FROM {table} ORDER BY id")]
                for table in ("orders","stock","stock_moves","repairs","events")}

    def test_replenishment_preserves_article_snapshot_and_receives_once(self):
        self.assertEqual(self.order(supplier="Fournisseur").status_code,302)
        with self.app.app_context():
            order=one("orders",1)
            self.assertEqual((order["kind"],order["label"],order["reference"],order["unit_cost"]),
                ("stock","Câble USB-C","USB-C",450))
            self.assertIsNone(order["repair_id"])
            self.assertEqual(one("stock",1)["qty"],0)
        self.post("/stock/1/edit",{"name":"Nouveau nom","sku":"NEW","location":"A3","minimum":"2","cost":"9"})
        self.post("/stock/orders/1/receive")
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            self.assertEqual(one("stock",1)["qty"],3)
            self.assertEqual(one("orders",1)["label"],"Câble USB-C")
            self.assertTrue(one("orders",1)["received_at"])
            self.assertEqual(get_db().execute("SELECT count(*) FROM stock_moves").fetchone()[0],1)

    def test_new_article_and_order_created_together_without_initial_stock(self):
        self.assertEqual(self.order(stock_mode="new",stock_id="",article_name="Chargeur USB-C",sku="CH-20",
            location="Étagère B",minimum="3",cost="12.25",qty="8").status_code,302)
        with self.app.app_context():
            order=one("orders",1)
            article=one("stock",order["stock_id"])
            self.assertEqual((article["qty"],article["minimum"],article["cost"]),(0,3,1225))
            self.assertEqual((article["name"],order["label"]),("Chargeur USB-C","Chargeur USB-C"))
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            self.assertEqual(one("stock",2)["qty"],8)

    def test_repair_part_receipt_logs_the_repair_without_stock_or_status_changes(self):
        before=self.snapshot()
        self.assertEqual(self.part(cost="55",reference="IP14-DSP",supplier="Pièces").status_code,302)
        self.assertEqual(self.post("/stock/orders/1/receive").status_code,302)
        after=self.snapshot()
        self.assertEqual(before["stock"],after["stock"])
        self.assertEqual(before["repairs"],after["repairs"])
        self.assertFalse(after["stock_moves"])
        order=after["orders"][0]
        self.assertEqual((order["kind"],order["stock_id"],order["repair_id"],order["unit_cost"]),("repair",None,1,5500))
        self.assertIn("Écran iPhone 14",after["events"][-1]["description"])
        self.assertIn("Pièce reçue",after["events"][-1]["description"])
        self.post("/stock/orders/1/receive")
        self.assertEqual(after,self.snapshot())

    def test_unassigned_part_needs_no_stock_article_or_device(self):
        self.assertEqual(self.part(repair_id="").status_code,302)
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            self.assertIsNone(one("orders",1)["repair_id"])
            self.assertEqual(get_db().execute("SELECT count(*) FROM stock").fetchone()[0],1)
            self.assertEqual(get_db().execute("SELECT count(*) FROM events").fetchone()[0],2)

    def test_invalid_order_forms_make_no_partial_changes(self):
        before=self.snapshot()
        for data in (
            {"kind":"unknown"},{"qty":"0"},{"qty":"-1"},{"qty":"1.5"},{"qty":"1000001"},
            {"cost":"NaN"},{"cost":"-2"},{"stock_mode":"other"},{"repair_id":"1"},
            {"stock_mode":"new","stock_id":"","article_name":""},
            {"stock_mode":"new","stock_id":"","article_name":"New","minimum":"-1"},
            {"stock_mode":"new","stock_id":"1","article_name":"New"}):
            with self.subTest(data=data):
                self.order(**data)
                self.assertEqual(before,self.snapshot())
        for data in ({"part_name":""},{"part_name":"x"*301},{"stock_id":"1"},{"repair_id":"-1"}):
            with self.subTest(data=data):
                self.part(**data)
                self.assertEqual(before,self.snapshot())

    def test_missing_and_closed_links_cannot_create_orders(self):
        before=self.snapshot()
        self.assertEqual(self.order(stock_id="999").status_code,404)
        self.assertEqual(self.part(repair_id="999").status_code,404)
        self.assertEqual(before,self.snapshot())
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET status='Remis',final_price=0 WHERE id=1")
            get_db().commit()
        before=self.snapshot()
        self.part()
        self.assertEqual(before,self.snapshot())

    def test_new_article_rolls_back_if_order_insertion_fails(self):
        before=self.snapshot()
        with self.app.app_context():
            get_db().execute("""CREATE TRIGGER reject_order BEFORE INSERT ON orders
                BEGIN SELECT RAISE(ABORT,'Test failure'); END""")
            get_db().commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.order(stock_mode="new",stock_id="",article_name="Temporary article")
        self.assertEqual(before,self.snapshot())

    def test_receive_rolls_back_all_changes_if_movement_fails(self):
        self.order()
        before=self.snapshot()
        with self.app.app_context():
            get_db().execute("""CREATE TRIGGER reject_movement BEFORE INSERT ON stock_moves
                BEGIN SELECT RAISE(ABORT,'Test failure'); END""")
            get_db().commit()
            with self.assertRaises(sqlite3.IntegrityError):
                receive_order(1)
        self.assertEqual(before,self.snapshot())

    def test_receive_rolls_back_part_receipt_if_event_fails(self):
        self.part()
        before=self.snapshot()
        with self.app.app_context():
            get_db().execute("""CREATE TRIGGER reject_event BEFORE INSERT ON events
                BEGIN SELECT RAISE(ABORT,'Test failure'); END""")
            get_db().commit()
            with self.assertRaises(sqlite3.IntegrityError):
                receive_order(1)
        self.assertEqual(before,self.snapshot())

    def test_simultaneous_receipts_increment_stock_exactly_once(self):
        self.order(qty="7")
        start=threading.Barrier(2)
        results=Queue()
        def receive():
            with self.app.app_context():
                start.wait(timeout=5)
                try:
                    receive_order(1)
                    results.put("received")
                except ValueError:
                    results.put("already received")
                except Exception as error:
                    results.put(repr(error))
        threads=[threading.Thread(target=receive) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=10)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertCountEqual([results.get_nowait(),results.get_nowait()],["received","already received"])
        with self.app.app_context():
            self.assertEqual(one("stock",1)["qty"],7)
            self.assertEqual(get_db().execute("SELECT count(*) FROM stock_moves").fetchone()[0],1)

    def test_technician_can_read_but_cannot_create_receive_or_move(self):
        self.order()
        before=self.snapshot()
        self.sign_in(2)
        page=self.client.get("/stock").get_data(as_text=True)
        self.assertNotIn('id="new-order"',page)
        self.assertNotIn('action="/stock/order"',page)
        for path,data in (("/stock",{"name":"Article"}),("/stock/order",{"stock_id":"1","qty":"3"}),
                          ("/stock/orders/1/receive",{}),("/stock/1/move",{"direction":"in","qty":"2","reason":"Test"})):
            self.assertEqual(self.post(path,data).status_code,403)
        self.assertEqual(before,self.snapshot())

    def test_create_and_receive_require_csrf(self):
        self.order()
        before=self.snapshot()
        for path in ("/stock/order","/stock/orders/1/receive"):
            self.assertEqual(self.client.post(path,data={"stock_id":"1","qty":"3"}).status_code,400)
        self.assertEqual(before,self.snapshot())

    def test_orders_page_has_qr_repair_selection_and_localized_types(self):
        self.order()
        self.part()
        page=self.client.get("/stock").get_data(as_text=True)
        self.assertIn('data-repair-select',page)
        self.assertIn('data-qr-select-for',page)
        self.assertIn('href="/repairs/1"',page)
        self.assertIn("Écran iPhone 14",page)
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        page=self.client.get("/stock").get_data(as_text=True)
        self.assertIn("Stock replenishment",page)
        self.assertIn("Repair part",page)

    def test_backup_roundtrip_preserves_both_order_types_and_received_state(self):
        self.order()
        self.part()
        self.post("/stock/orders/1/receive")
        before=self.snapshot()
        with self.app.app_context():
            payload=export_data()
            restore_data(copy.deepcopy(payload))
            self.assertEqual(get_db().execute("PRAGMA foreign_key_check").fetchall(),[])
        restored=self.snapshot()
        for original,current in zip(before["repairs"],restored["repairs"]):
            self.assertNotEqual(original["photo"],current["photo"])
            self.assertTrue((Path(self.app.config["UPLOAD_FOLDER"])/current["photo"]).is_file())
            original["photo"]=current["photo"]
        self.assertEqual(before,self.snapshot())
        self.post("/stock/orders/1/receive")
        self.assertEqual(before,self.snapshot())

    def test_legacy_json_orders_get_stock_defaults_without_receipt_dates(self):
        self.order()
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            payload=export_data()
            order=payload["tables"]["orders"][0]
            for field in ("kind","repair_id","label","reference","unit_cost","received_at"):
                order.pop(field)
            restore_data(payload)
            order=one("orders",1)
            self.assertEqual((order["kind"],order["label"],order["unit_cost"]),("stock","Câble USB-C",450))
            self.assertEqual((order["state"],order["received_at"]),("Reçue",""))
        self.post("/stock/orders/1/receive")
        with self.app.app_context():
            self.assertEqual(one("stock",1)["qty"],3)

    def test_invalid_backup_orders_keep_existing_data(self):
        self.order()
        before=self.snapshot()
        with self.app.app_context():
            payload=export_data()
            for bad in ({"kind":"repair"},{"stock_id":999},{"repair_id":1},{"qty":0},{"unit_cost":-1},
                        {"received_at":"not a date"},{"reference":"x"*101}):
                with self.subTest(bad=bad):
                    invalid=copy.deepcopy(payload)
                    invalid["tables"]["orders"][0].update(bad)
                    with self.assertRaises(ValueError): restore_data(invalid)
        self.assertEqual(before,self.snapshot())


class OrderMigrationTests(unittest.TestCase):
    LEGACY_ORDERS="""CREATE TABLE orders (
        id INTEGER PRIMARY KEY,stock_id INTEGER NOT NULL REFERENCES stock(id),
        qty INTEGER NOT NULL CHECK(qty>0),supplier TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'À commander',created_at TEXT NOT NULL)"""

    def test_legacy_sqlite_migration_preserves_ids_states_and_stock_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            database=root/"legacy.sqlite"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE stock(id INTEGER PRIMARY KEY,name TEXT NOT NULL,sku TEXT NOT NULL DEFAULT '',location TEXT NOT NULL DEFAULT '',qty INTEGER NOT NULL,minimum INTEGER NOT NULL,cost INTEGER NOT NULL)")
                connection.execute(self.LEGACY_ORDERS)
                connection.execute("INSERT INTO stock(id,name,sku,qty,minimum,cost) VALUES(7,'Article legacy','LEG',2,1,399)")
                connection.execute("INSERT INTO orders VALUES(51,7,2,'Supplier','Reçue','2025-10-01T10:00:00')")
                connection.execute("INSERT INTO orders VALUES(62,7,5,'Supplier','Commandée','2025-10-02T10:00:00')")
            app=create_app({"TESTING":True,"SECRET_KEY":"migration","DATABASE":str(database),"UPLOAD_FOLDER":str(root/"photos")})
            with app.app_context():
                connection=get_db()
                self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0],27)
                stock_column=next(row for row in connection.execute("PRAGMA table_info(orders)") if row["name"]=="stock_id")
                self.assertFalse(stock_column["notnull"])
                self.assertEqual((one("orders",51)["state"],one("orders",62)["state"]),("Reçue","Commandée"))
                self.assertEqual((one("orders",62)["label"],one("orders",62)["unit_cost"]),("Article legacy",399))
                initialize()
                self.assertEqual([row["id"] for row in connection.execute("SELECT id FROM orders ORDER BY id")],[51,62])
                with self.assertRaises(ValueError): receive_order(51)
                receive_order(62)
                self.assertEqual(one("stock",7)["qty"],7)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_bad_legacy_relation_rolls_back_the_table_rebuild(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory=sqlite3.Row
            connection.execute("CREATE TABLE stock(id INTEGER PRIMARY KEY,name TEXT,sku TEXT,cost INTEGER)")
            connection.execute("CREATE TABLE repairs(id INTEGER PRIMARY KEY)")
            connection.execute(self.LEGACY_ORDERS)
            connection.execute("INSERT INTO orders VALUES(9,999,1,'Supplier','À commander','2025-10-02')")
            connection.commit()
            connection.execute("PRAGMA foreign_keys=ON")
            with self.assertRaises(sqlite3.IntegrityError): _migrate_orders(connection)
            self.assertEqual(connection.execute("SELECT stock_id FROM orders WHERE id=9").fetchone()[0],999)
            self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='orders_v014_new'").fetchone())


if __name__=="__main__":
    unittest.main()
