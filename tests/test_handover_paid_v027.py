"""Handover defaults the repair payment without charging or overriding corrections."""
import unittest
from unittest.mock import patch
from flask import template_rendered
from tests import test_auth_v012 as account_fixtures
from montek.db import get_db
from montek.services import create_repair
from montek.repair_billing import billing_summary


STAMP='2026-10-15T09:00:00+00:00'


class HandoverPaidV027Tests(unittest.TestCase):
    tearDown=account_fixtures.AccountTests.tearDown
    post=account_fixtures.AccountTests.post
    bootstrap=account_fixtures.AccountTests.bootstrap
    create_member=account_fixtures.AccountTests.create_member
    member=account_fixtures.AccountTests.member
    login=account_fixtures.AccountTests.login

    def setUp(self):
        account_fixtures.AccountTests.setUp(self)
        self.bootstrap()
        with self.app.app_context():
            self.repair_id=create_repair({'client':'Handover fixture','contact':'test@example.test',
                'model':'Laptop','problem':'Screen','accessories':'','location':'A1','due':'2030-01-01'})
            get_db().execute("UPDATE repairs SET status='Prêt',final_price=12000 WHERE id=?",(self.repair_id,))
            get_db().commit()
        self.path=f'/repairs/{self.repair_id}/status'

    def row(self):
        with self.app.app_context():
            return dict(get_db().execute('SELECT * FROM repairs WHERE id=?',(self.repair_id,)).fetchone())

    def change(self,**fields):
        with self.app.app_context():
            get_db().execute('UPDATE repairs SET '+','.join(key+'=?' for key in fields)+' WHERE id=?',
                             (*fields.values(),self.repair_id))
            get_db().commit()

    def handover(self,client=None,**fields):
        return self.post(self.path,{'status':'Remis','expected_status':'Prêt','confirm_handover':'yes',**fields},client=client)

    def payment(self,paid):
        row=self.row()
        with self.app.app_context():
            summary=billing_summary(row)
        return self.post(f'/repairs/{self.repair_id}/payment',{'target':'repair','paid':str(paid),
            'expected_paid':str(int(summary['repair_paid'])),'expected_paid_at':row['repair_paid_at'],
            'expected_amount':str(summary['repair_amount'])})

    def test_handover_marks_only_repair_paid_at_its_final_price(self):
        before=self.row()
        self.assertEqual(self.handover().status_code,302)
        row=self.row()
        self.assertEqual((row['status'],row['repair_paid'],row['repair_paid_amount']),('Remis',1,12000))
        self.assertEqual(row['repair_paid_at'],row['handed_over_at'])
        self.assertTrue(row['repair_paid_at'])
        for key in ('diagnostic_paid','diagnostic_paid_at','diagnostic_waived','estimated_price','final_price'):
            self.assertEqual(row[key],before[key])

    def test_correction_after_handover_survives_same_status_save(self):
        self.handover()
        self.assertEqual(self.payment(0).status_code,302)
        row=self.row()
        self.assertEqual((row['repair_paid'],row['repair_paid_at'],row['repair_paid_amount']),(0,'',None))
        self.assertEqual(self.handover(expected_status='Remis').status_code,302)
        self.assertEqual(self.row(),row)
        self.assertEqual(self.payment(1).status_code,302)
        self.assertEqual(self.row()['repair_paid'],1)

    def test_zero_price_and_free_diagnostic_remain_distinct(self):
        self.change(final_price=0)
        self.handover()
        self.assertEqual((self.row()['repair_paid'],self.row()['repair_paid_amount']),(1,0))
        self.change(status='Prêt',final_price=12000,diagnostic_waived=1,repair_paid=0,
                    repair_paid_at='',repair_paid_amount=None)
        self.handover()
        row=self.row()
        with self.app.app_context():summary=billing_summary(row)
        self.assertEqual((row['diagnostic_paid'],row['diagnostic_paid_at']),(0,''))
        self.assertTrue(summary['diagnostic_waived'])
        self.assertEqual(summary['diagnostic_fee'],0)
        self.assertTrue(summary['repair_paid'])

    def test_existing_payment_date_is_preserved(self):
        self.change(repair_paid=1,repair_paid_amount=12000,repair_paid_at=STAMP,
                    diagnostic_paid=1,diagnostic_paid_at=STAMP)
        self.handover()
        self.assertEqual(self.row()['repair_paid_at'],STAMP)
        self.assertEqual(self.row()['diagnostic_paid_at'],STAMP)

    def test_signature_requirements_and_stale_status_cannot_mark_paid(self):
        before=self.row()
        self.assertEqual(self.handover(confirm_handover='').status_code,422)
        self.assertEqual(self.row(),before)
        self.assertEqual(self.handover(expected_status='En réparation').status_code,302)
        self.assertEqual(self.row(),before)

    def test_a_new_price_at_handover_is_the_recorded_payment_amount(self):
        self.change(status='Réparation terminée',repair_paid=1,repair_paid_amount=12000,repair_paid_at=STAMP)
        self.assertEqual(self.handover(expected_status='Réparation terminée',final_price='130').status_code,302)
        row=self.row()
        self.assertEqual((row['final_price'],row['repair_paid'],row['repair_paid_amount']),(13000,1,13000))
        self.assertNotEqual(row['repair_paid_at'],STAMP)

    def test_event_failure_rolls_back_status_and_payment(self):
        from montek import services
        original=services.event
        def fail_payment_event(repair_id,description):
            if description=='Réparation indiquée payée à la remise':
                raise ValueError('simulated write failure')
            return original(repair_id,description)
        before=self.row()
        with patch('montek.services.event',side_effect=fail_payment_event):
            self.assertEqual(self.handover().status_code,302)
        self.assertEqual(self.row(),before)

    def test_technician_handover_does_not_grant_manual_payment_rights(self):
        tech=self.member('handover-tech')
        self.assertEqual(self.handover(client=tech).status_code,302)
        row=self.row()
        self.assertEqual(row['repair_paid'],1)
        response=self.post(f'/repairs/{self.repair_id}/payment',{'target':'repair','paid':'0',
            'expected_paid':'1','expected_paid_at':row['repair_paid_at'],'expected_amount':'12000'},client=tech)
        self.assertEqual(response.status_code,403)
        self.assertEqual(self.row(),row)

    def test_estimate_return_is_local_and_preserves_filters(self):
        self.change(status='En réparation',final_price=None)
        response=self.post(f'/repairs/{self.repair_id}/estimate',{'estimated_price':'77',
            'expected_estimate':'','return_to':'/repairs?priority=urgent&assigned=unassigned'})
        self.assertEqual(response.location,'/repairs?priority=urgent&assigned=unassigned')
        self.assertEqual(self.row()['estimated_price'],7700)
        response=self.post(f'/repairs/{self.repair_id}/estimate',{'estimated_price':'78',
            'expected_estimate':'7700','return_to':'https://untrusted.example/repairs'})
        self.assertEqual(response.location,f'/repairs/{self.repair_id}')

    def test_dashboard_small_order_tile_counts_only_pending_orders(self):
        with self.app.app_context():
            db=get_db()
            stock_id=db.execute("INSERT INTO stock(name,qty,minimum,cost) VALUES('Cable',0,1,500)").lastrowid
            for kind,state in (('stock','À commander'),('repair','À commander'),('repair','Reçue')):
                db.execute('INSERT INTO orders(kind,stock_id,repair_id,label,qty,state,created_at) VALUES(?,?,?,?,1,?,?)',
                    (kind,stock_id if kind=='stock' else None,self.repair_id if kind=='repair' else None,'Part',state,STAMP))
            db.commit()
        contexts=[]
        def receive(sender,template,context,**extra):contexts.append(context)
        with template_rendered.connected_to(receive,self.app):
            response=self.client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(contexts[-1]['pending_orders'],{'total':2,'parts':1,'stock':1})
        self.assertIn('Commandes en cours · 2',response.get_data(as_text=True))


if __name__=='__main__':unittest.main()
