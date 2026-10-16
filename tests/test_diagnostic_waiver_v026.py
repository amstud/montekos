"""A complimentary diagnostic is an explicit fee decision, never a payment."""
import copy
import sqlite3
import unittest
from unittest.mock import patch
from tests import test_auth_v012 as account_fixture
from montek.backup import export_data, restore_data
from montek.db import get_db, initialize
from montek.repair_billing import billing_summary
from montek.services import create_repair


STAMP = '2026-10-15T10:00:00+00:00'


class DiagnosticWaiverV026Tests(unittest.TestCase):
    tearDown = account_fixture.AccountTests.tearDown
    post = account_fixture.AccountTests.post
    bootstrap = account_fixture.AccountTests.bootstrap
    create_member = account_fixture.AccountTests.create_member
    login = account_fixture.AccountTests.login
    member = account_fixture.AccountTests.member
    user = account_fixture.AccountTests.user

    def setUp(self):
        account_fixture.AccountTests.setUp(self)
        self.bootstrap()
        with self.app.app_context():
            self.repair_id = create_repair({'client':'Fee Client','contact':'5145550100',
                'model':'Fee Laptop','problem':'Screen','accessories':'','location':'A1','due':'2030-01-01'})
            get_db().execute('UPDATE repairs SET estimated_price=10000 WHERE id=?',(self.repair_id,))
            get_db().commit()
        self.path = f'/repairs/{self.repair_id}/diagnostic-fee'

    def row(self):
        with self.app.app_context():
            return dict(get_db().execute('SELECT * FROM repairs WHERE id=?',(self.repair_id,)).fetchone())

    def summary(self):
        with self.app.app_context():
            return billing_summary(get_db().execute('SELECT * FROM repairs WHERE id=?',(self.repair_id,)).fetchone())

    def change(self, **values):
        with self.app.app_context():
            get_db().execute('UPDATE repairs SET '+','.join(key+'=?' for key in values)+' WHERE id=?',(*values.values(),self.repair_id))
            get_db().commit()

    def fields(self, waived='1'):
        row = self.row()
        summary = self.summary()
        return {'waived':waived, 'expected_waived':str(row['diagnostic_waived']),
            'expected_amount':'' if summary['repair_amount'] is None else str(summary['repair_amount']),
            'expected_diagnostic_paid':str(row['diagnostic_paid']),
            'expected_diagnostic_paid_at':row['diagnostic_paid_at']}

    def waive(self, waived='1', client=None, **overrides):
        return self.post(self.path, {**self.fields(waived),**overrides},client=client)

    def test_waiver_and_restore_change_only_explicit_fee_decision(self):
        self.change(repair_paid=1,repair_paid_at=STAMP,repair_paid_amount=10000)
        before = self.row()
        self.assertEqual(self.waive().status_code,302)
        waived = self.row()
        self.assertEqual({**before,'diagnostic_waived':1},waived)
        self.assertEqual((self.summary()['diagnostic_fee'],self.summary()['diagnostic_waived']), (0,True))
        self.assertTrue(self.summary()['repair_paid'])
        self.assertFalse(self.summary()['diagnostic_paid'])
        self.assertEqual(self.waive('0').status_code,302)
        self.assertEqual(self.row(),before)
        self.assertEqual(self.summary()['diagnostic_fee'],3500)

    def test_known_positive_price_required_with_final_price_precedence(self):
        for fields in ({'estimated_price':None},{'estimated_price':0},
                       {'estimated_price':10000,'final_price':0},
                       {'estimated_price':10000,'final_price':None,'status':'Annulé'}):
            with self.subTest(fields=fields):
                self.change(estimated_price=None,final_price=None,status='À diagnostiquer')
                self.change(**fields)
                before = self.row()
                self.waive()
                self.assertEqual(self.row(),before)
        self.change(status='Prêt',final_price=9000,estimated_price=None)
        self.assertEqual(self.waive().status_code,302)
        self.assertTrue(self.summary()['diagnostic_waived'])
        self.assertEqual(self.summary()['repair_amount'],9000)

    def test_calculated_quote_can_supply_repair_price(self):
        self.change(estimated_price=None)
        with self.app.app_context():
            get_db().execute('INSERT INTO quote_items(repair_id,label,part,shipping,labor) VALUES(?,?,?,?,?)',
                             (self.repair_id,'Screen',10000,0,0))
            get_db().commit()
        self.assertEqual(self.waive().status_code,302)
        self.assertTrue(self.summary()['diagnostic_waived'])

    def test_paid_diagnostic_cannot_be_waived_or_refunded_implicitly(self):
        self.change(diagnostic_paid=1,diagnostic_paid_at=STAMP,repair_paid=1,repair_paid_at=STAMP,repair_paid_amount=10000)
        before = self.row()
        response = self.waive()
        self.assertEqual(self.row(),before)
        self.assertIn('Corrigez',self.client.get(response.location).get_data(as_text=True))

    def test_cancelled_or_missing_amount_suspends_offer_without_erasing_decision(self):
        self.waive()
        for values in ({'status':'Annulé'}, {'status':'En réparation','estimated_price':None}):
            self.change(**values)
            summary = self.summary()
            self.assertFalse(summary['diagnostic_waived'])
            self.assertTrue(summary['diagnostic_waiver_selected'])
            self.assertEqual(summary['diagnostic_fee'],3500)
            self.assertEqual(self.row()['diagnostic_waived'],1)
            self.assertIn('Offre suspendue',self.client.get(f'/repairs/{self.repair_id}').get_data(as_text=True))
        self.change(status='Annulé')
        self.assertEqual(self.waive('0').status_code,302)
        self.assertEqual(self.row()['diagnostic_waived'],0)

    def test_diagnostic_payment_routes_cannot_mark_waived_fee_paid(self):
        self.waive()
        before = self.row()
        self.post(f'/repairs/{self.repair_id}/payment',{'target':'diagnostic','paid':'1',
            'expected_paid':'0','expected_paid_at':'','expected_amount':'0'})
        self.assertEqual(self.row(),before)
        self.post(f'/repairs/{self.repair_id}/billing',{'estimated_price':'100','diagnostic_paid':'1','repair_paid':'0',
            'expected_amount':'10000','expected_diagnostic_paid':'0','expected_diagnostic_paid_at':'',
            'expected_repair_paid':'0','expected_repair_paid_at':''})
        self.assertEqual(self.row(),before)
        # The independent repair payment remains available and unchanged in amount.
        self.post(f'/repairs/{self.repair_id}/payment',{'target':'repair','paid':'1',
            'expected_paid':'0','expected_paid_at':'','expected_amount':'10000'})
        self.assertTrue(self.summary()['repair_paid'])
        self.assertTrue(self.summary()['diagnostic_waived'])

    def test_fee_update_rolls_back_if_journal_write_fails(self):
        before = self.row()
        with patch('montek.repair_billing.event',side_effect=RuntimeError('journal unavailable')):
            with self.assertRaises(RuntimeError):
                self.waive()
        self.assertEqual(self.row(),before)

    def test_billing_staff_can_restore_fee_then_record_its_payment(self):
        desk = self.member('fee-desk','front_desk')
        self.assertEqual(self.waive(client=desk).status_code,302)
        self.assertEqual(self.waive('0',client=desk).status_code,302)
        self.assertEqual(self.post(f'/repairs/{self.repair_id}/payment',{
            'target':'diagnostic','paid':'1','expected_paid':'0',
            'expected_paid_at':'','expected_amount':'3500'},client=desk).status_code,302)
        self.assertTrue(self.summary()['diagnostic_paid'])
        self.assertFalse(self.summary()['diagnostic_waived'])

    def test_stale_missing_or_invalid_snapshots_never_change_fee_or_payments(self):
        good = self.fields()
        before = self.row()
        variants = [{key:value for key,value in good.items() if key != omitted} for omitted in good]
        variants += [{**good,'waived':value} for value in ('','2','true','-1')]
        variants += [{**good,key:value} for key,value in (
            ('expected_waived','1'),('expected_amount','9999'),
            ('expected_diagnostic_paid','1'),('expected_diagnostic_paid_at',STAMP))]
        for fields in variants:
            with self.subTest(fields=fields):
                self.post(self.path,fields)
                self.assertEqual(self.row(),before)
        stale = self.fields()
        self.change(final_price=12000)
        before = self.row()
        self.post(self.path,stale)
        self.assertEqual(self.row(),before)
        fresh = self.fields()
        self.change(diagnostic_paid=1,diagnostic_paid_at=STAMP)
        before = self.row()
        self.post(self.path,fresh)
        self.assertEqual(self.row(),before)

    def test_permission_csrf_kiosk_and_forged_financial_fields(self):
        tech = self.member('fee-tech')
        before = self.row()
        self.assertEqual(self.waive(client=tech).status_code,403)
        self.assertEqual(self.client.post(self.path,data=self.fields()).status_code,400)
        for key in ('estimated_price','final_price','diagnostic_paid','repair_paid'):
            self.assertEqual(self.waive(**{key:'1'}).status_code,403)
        self.assertEqual(self.row(),before)
        self.client.get('/intakes')
        self.post('/intake/start',{'kind':'intake'})
        self.assertEqual(self.waive().status_code,302)
        self.assertEqual(self.row(),before)

    def test_three_receipts_and_quote_show_complimentary_without_unpaid_diagnostic(self):
        self.waive()
        html = self.client.get(f'/repairs/{self.repair_id}/receipt').get_data(as_text=True)
        self.assertEqual(html.count('data-receipt-copy='),3)
        self.assertEqual(html.count('Offert avec la réparation'),3)
        self.assertEqual(html.count('<s>35,00'),3)
        self.assertIn('100,00',html)
        self.assertNotIn('35,00 $ · Non payé',html)
        quote = self.client.get(f'/repairs/{self.repair_id}/quote').get_data(as_text=True)
        self.assertIn('Offert avec la réparation',quote)
        self.assertIn('<s>35,00',quote)
        self.assertIn('100,00',quote)

    def test_backup_roundtrip_legacy_defaults_and_strict_new_values(self):
        self.change(priority='high')
        self.waive()
        with self.app.app_context():
            original = export_data()
            restore_data(copy.deepcopy(original))
            self.assertEqual(export_data()['tables']['repairs'][0]['diagnostic_waived'],1)
            self.assertEqual(export_data()['tables']['repairs'][0]['priority'],'high')
            for field,invalid in (('diagnostic_waived',True),('diagnostic_waived',2),
                                  ('priority','Urgent'),('priority',''),('diagnostic_paid',1)):
                payload = copy.deepcopy(original)
                payload['tables']['repairs'][0][field] = invalid
                with self.subTest(field=field,invalid=invalid),self.assertRaises(ValueError):
                    restore_data(payload)
                self.assertEqual(export_data()['tables']['repairs'],original['tables']['repairs'])
            legacy = copy.deepcopy(original)
            del legacy['tables']['repairs'][0]['priority']
            del legacy['tables']['repairs'][0]['diagnostic_waived']
            restore_data(legacy)
            row = dict(get_db().execute('SELECT * FROM repairs WHERE id=?',(self.repair_id,)).fetchone())
            self.assertEqual((row['priority'],row['diagnostic_waived']),('normal',0))

    def test_migration_converts_old_urgent_task_once_and_enforces_columns(self):
        with self.app.app_context():
            db = get_db()
            db.execute('ALTER TABLE repairs DROP COLUMN priority')
            db.execute('ALTER TABLE repairs DROP COLUMN diagnostic_waived')
            db.execute("INSERT INTO tasks(repair_id,title,due,priority) VALUES(?,?,?,'urgent')",(self.repair_id,'Urgent','2030-01-01'))
            db.commit()
            initialize()
            row = db.execute('SELECT * FROM repairs WHERE id=?',(self.repair_id,)).fetchone()
            self.assertEqual((row['priority'],row['diagnostic_waived']),('urgent',0))
            db.execute("UPDATE repairs SET priority='low' WHERE id=?",(self.repair_id,))
            db.commit()
            initialize()
            self.assertEqual(db.execute('SELECT priority FROM repairs WHERE id=?',(self.repair_id,)).fetchone()[0],'low')
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],27)
            for sql in ("UPDATE repairs SET priority='critical'",'UPDATE repairs SET diagnostic_waived=2'):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)
                db.rollback()


if __name__ == '__main__':
    unittest.main()
