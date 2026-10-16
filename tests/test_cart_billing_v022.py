import json
import unittest
from unittest.mock import patch
import test_app as repairs_fixture
import test_auth_v012 as accounts_fixture
import test_sales_v019 as sales_fixture
import test_square_v021 as square_fixture
from montek.db import get_db
from montek.repair_billing import billing_summary


class CustomCartTests(sales_fixture._SalesFixture):
    def custom(self,name="Article libre",price="20",state=None):
        state=state or self.state()
        return self.post('/prices/cart/custom',{'name':name,'unit_price':price,'quantity':'1','revision':state['revision']})

    def test_custom_lines_have_independent_identity_and_snapshot_without_catalogue_entry(self):
        state=self.custom().get_json()
        state=self.custom(state=state).get_json()
        self.assertEqual(len(state['items']),2)
        first,second=state['items']
        self.assertIsNone(first['product_id'])
        self.assertNotEqual(first['line_id'],second['line_id'])
        changed=self.post('/prices/cart/item',{'line_id':first['line_id'],'quantity':'3','revision':state['revision']}).get_json()
        self.assertEqual([item['quantity'] for item in changed['items']],[3,1])
        self.assertEqual(self.checkout(changed).status_code,201)
        invoices,items=self.snapshots()
        self.assertEqual(invoices[0]['subtotal'],8000)
        self.assertEqual([item['product_id'] for item in items],[None,None])
        self.assertEqual([item['unit_price'] for item in items],[2000,2000])

    def test_price_override_changes_only_cart_and_invoice(self):
        state=self.add().get_json()
        state=self.post('/prices/cart/price',{'line_id':state['items'][0]['line_id'],'unit_price':'20,00','revision':state['revision']}).get_json()
        self.assertEqual(state['total'],2300)
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT price FROM price_products WHERE id=1').fetchone()[0],1495)
        self.assertEqual(self.checkout(state).status_code,201)
        self.assertEqual(self.snapshots()[1][0]['unit_price'],2000)
        html=self.client.get('/prices/invoices/1').get_data(as_text=True)
        self.assertEqual(html.count('data-print-copy='),3)

    def test_invalid_custom_prices_and_missing_names_leave_cart_unchanged(self):
        original=self.state()
        for value in ('','-1','NaN','1e100','1000001'):
            self.assertEqual(self.custom(price=value).status_code,422)
            self.assertEqual(self.state()['items'],[])
        self.assertEqual(self.custom(name='').status_code,422)
        self.assertEqual(self.state()['checkout_key'],original['checkout_key'])

    def test_stale_price_override_cannot_replace_newer_cart(self):
        stale=self.add().get_json()
        current=self.custom(state=stale).get_json()
        result=self.post('/prices/cart/price',{'line_id':stale['items'][0]['line_id'],'unit_price':'1','revision':stale['revision']})
        self.assertEqual(result.status_code,409)
        self.assertEqual(self.state()['items'],current['items'])

    def test_catalogue_ids_cannot_mutate_another_custom_line(self):
        state=self.custom().get_json()
        result=self.post('/prices/cart/item',{'line_id':'c'+'a'*32,'quantity':'0','revision':state['revision']})
        self.assertEqual(result.status_code,422)
        self.assertEqual(self.state()['items'],state['items'])

    def test_price_reduction_clamps_fixed_discount(self):
        state=self.add().get_json()
        state=self.adjust('fixed','10',state=state).get_json()
        state=self.post('/prices/cart/price',{'product_id':'1','unit_price':'5','revision':state['revision']}).get_json()
        self.assertEqual((state['subtotal'],state['discount'],state['total']),(500,500,0))


class PendingSquareCustomTests(unittest.TestCase):
    def test_pending_square_rejects_custom_items_and_price_override(self):
        case=square_fixture.SquareTests();case.setUp()
        try:
            state,_,_=case.pending()
            for path,data in (('/prices/cart/custom',{'name':'Extra','unit_price':'20'}),
                              ('/prices/cart/price',{'product_id':'1','unit_price':'20'})):
                self.assertEqual(case.post(path,{**data,'revision':state['revision']}).status_code,422)
            self.assertEqual(case.state()['items'],state['items'])
        finally:case.tearDown()


class BillingAndDeletionTests(unittest.TestCase):
    def setUp(self):
        self.case=repairs_fixture.MontekTests();self.case.setUp()
        self.app=self.case.app;self.client=self.case.client

    def tearDown(self):self.case.tearDown()

    def summary(self):
        with self.app.app_context():
            return billing_summary(get_db().execute('SELECT * FROM repairs WHERE id=1').fetchone())

    def bill(self,**fields):
        current=self.summary()
        with self.app.app_context():
            repair=dict(get_db().execute('SELECT * FROM repairs WHERE id=1').fetchone())
        data={'expected_amount':'' if current['repair_amount'] is None else str(current['repair_amount']),
              **{'expected_'+flag:str(int(current[flag])) for flag in ('diagnostic_paid','repair_paid')},
              **{'expected_'+flag+'_at':repair[flag+'_at'] for flag in ('diagnostic_paid','repair_paid')},
              'diagnostic_paid':'0','repair_paid':'0',**fields}
        return self.case.post('/repairs/1/billing',data)

    def test_diagnostic_and_repair_payments_are_independent_and_receipt_has_estimate(self):
        self.bill(estimated_price='120',diagnostic_paid='1')
        self.assertEqual((self.summary()['diagnostic_paid'],self.summary()['repair_paid']),(True,False))
        self.bill(repair_paid='1',diagnostic_paid='1')
        self.assertEqual(self.summary()['estimated_total'],12000)
        self.assertTrue(self.summary()['repair_paid'])
        html=self.client.get('/repairs/1/receipt').get_data(as_text=True)
        self.assertIn('120,00',html)
        self.assertEqual(html.count('data-receipt-copy='),3)

    def test_payment_requires_known_amount_and_cannot_confirm_changed_estimate_silently(self):
        self.bill(repair_paid='1')
        self.assertFalse(self.summary()['repair_paid'])
        self.bill(estimated_price='100',repair_paid='1')
        self.assertTrue(self.summary()['repair_paid'])
        self.bill(estimated_price='150',repair_paid='1')
        self.assertEqual(self.summary()['estimated_total'],10000)

    def test_ready_price_change_preserves_diagnostic_payment_and_resets_repair_payment(self):
        self.bill(estimated_price='100',diagnostic_paid='1',repair_paid='1')
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET status='Prêt',final_price=10000 WHERE id=1");get_db().commit()
        self.case.post('/repairs/1/price',{'expected_status':'Prêt','expected_price':'10000','final_price':'120','confirm_price':'yes'})
        self.assertTrue(self.summary()['diagnostic_paid'])
        self.assertFalse(self.summary()['repair_paid'])

    def test_missing_photo_cannot_create_a_repair(self):
        with self.client.session_transaction() as session:token=session['csrf_token']
        response=self.client.post('/repairs/new',data={'csrf_token':token,'client':'Other','model':'Phone','problem':'Broken','due':'2030-01-01'})
        self.assertEqual(response.status_code,422)
        with self.app.app_context():self.assertEqual(get_db().execute('SELECT count(*) FROM repairs').fetchone()[0],1)

    def test_delete_detaches_tasks_orders_and_preserves_client(self):
        self.case.post('/tasks',{'title':'Task','repair_id':'1','due':'2030-01-01'})
        self.case.post('/repairs/1/delete',{'confirm_repair_id':'wrong'})
        with self.app.app_context():self.assertEqual(get_db().execute('SELECT count(*) FROM repairs').fetchone()[0],1)
        self.case.post('/repairs/1/delete',{'confirm_repair_id':'1'})
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT count(*) FROM repairs').fetchone()[0],0)
            self.assertEqual(get_db().execute('SELECT count(*) FROM clients').fetchone()[0],1)
            self.assertIsNone(get_db().execute('PRAGMA foreign_key_check').fetchone())
