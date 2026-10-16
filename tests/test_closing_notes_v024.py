import unittest
import test_auth_v012 as account_fixtures
from montek.db import get_db


class ClosingNotesTests(unittest.TestCase):
    setUp=account_fixtures.AccountTests.setUp
    tearDown=account_fixtures.AccountTests.tearDown
    post=account_fixtures.AccountTests.post
    bootstrap=account_fixtures.AccountTests.bootstrap

    def test_summary_contains_active_work_and_legacy_stock_names_without_automatic_send(self):
        self.bootstrap()
        with self.app.app_context():
            db=get_db()
            db.execute("INSERT INTO repairs(client,model,problem,due,created_at) VALUES('Client <script>','iPhone','Screen issue','2026-10-20','2026-10-14')")
            db.execute("INSERT INTO repairs(client,model,problem,due,created_at,status) VALUES('Closed','CANCELLED_SECRET','Issue','2026-10-20','2026-10-14','Annulé')")
            stock=db.execute("INSERT INTO stock(name,qty,minimum,cost) VALUES('USB-C TEST CABLE',0,1,500)").lastrowid
            db.execute("INSERT INTO orders(stock_id,qty,supplier,state,created_at) VALUES(?,2,'Supplier','Commandée','2026-10-14')",(stock,))
            db.commit()
        response=self.client.get('/closing-notes?language=en&date=2026-10-14')
        self.assertEqual(response.status_code,200)
        html=response.get_data(as_text=True)
        self.assertIn('Closing notes for 2026-10-14',html)
        self.assertIn('USB-C TEST CABLE',html)
        self.assertIn('Screen issue',html)
        self.assertNotIn('CANCELLED_SECRET',html)
        self.assertIn('Client &lt;script&gt;',html)
        self.assertNotIn('https://wa.me/?text=',html)
        self.assertIn('https://web.whatsapp.com/',html)

    def test_customer_cannot_open_staff_summary_and_invalid_inputs_are_rejected(self):
        self.bootstrap()
        self.assertEqual(self.client.get('/closing-notes?date=invalid').status_code,400)
        self.assertEqual(self.client.get('/closing-notes?language=de').status_code,400)
        with self.client.session_transaction() as session:
            session['customer_mode']=True
        response=self.client.get('/closing-notes')
        self.assertEqual(response.status_code,302)
        self.assertIn('/intake',response.location)

    def test_print_button_has_simple_label_while_three_copies_remain(self):
        self.bootstrap()
        self.post('/repairs/new',{'client':'Test','contact':'test@example.test','device_type':'phone','brand':'Test','model':'Phone','problem':'Issue','due':'2026-10-20','location':'A1'})
        response=self.client.get('/repairs/1/receipt')
        self.assertEqual(response.status_code,200)
        html=response.get_data(as_text=True)
        self.assertNotIn('Imprimer les 3 copies</button>',html)
        self.assertIn('Imprimer</button>',html)
        self.assertEqual(html.count('data-receipt-copy='),3)
