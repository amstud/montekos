import unittest
import uuid

import test_auth_v012 as account_fixtures
import test_reports_v014 as report_fixtures
from montek.db import get_db


class DailyReportReceiptTests(unittest.TestCase):
    setUp=report_fixtures.ReportPeriodTests.setUp
    tearDown=report_fixtures.ReportPeriodTests.tearDown
    add=report_fixtures.ReportPeriodTests.add
    page=report_fixtures.ReportPeriodTests.page

    def invoice(self,stamp,payment='card',subtotal=1000,tps=50,tvq=100,**extra):
        values={'checkout_key':uuid.uuid4().hex,'owner_key':'session:'+uuid.uuid4().hex,
                'shop_name':'Test shop','created_at':stamp,'payment_method':payment,
                'discount_type':'none','discount':0,'subtotal':subtotal,'taxable':subtotal,
                'tps':tps,'tvq':tvq,'total':subtotal+tps+tvq,'tps_rate':'5','tvq_rate':'9.975',**extra}
        if values.get('provider')=='square':
            values['square_checkout_id']=uuid.uuid4().hex
        columns=','.join(values)
        slots=','.join('?' for _ in values)
        return get_db().execute(f'INSERT INTO sales_invoices({columns}) VALUES({slots})',list(values.values())).lastrowid

    def test_daily_receipt_matches_report_toronto_totals_and_keeps_retail_separate(self):
        with self.app.app_context():
            self.invoice('2026-10-02T03:59:59+00:00',provider='square',square_environment='production')
            self.invoice('2026-10-01T04:00:00+00:00','cash',subtotal=1001,cash_payable=1150)
            self.invoice('2026-10-01T03:59:59+00:00')
            self.invoice('2026-10-02T04:00:00+00:00')
            self.invoice('2026-10-01T16:00:00+00:00',subtotal=99999,tps=0,tvq=0,
                         provider='square',square_environment='sandbox')
            get_db().commit()
        response,context=self.page('/reports/print?date=2026-10-01')
        _,daily=self.page('/reports?period=day&date=2026-10-01')
        report,sales=context['report'],context['sales']
        self.assertEqual(report['arrivals'],daily['report']['arrivals'])
        self.assertEqual(report['returned'],2)
        self.assertEqual(report['returned_amount'],10000)
        self.assertEqual(report['returned_amount'],daily['report']['returned_amount'])
        self.assertEqual(sales['count'],2)
        self.assertEqual(sales['subtotal'],2001)
        self.assertEqual(sales['tps'],100)
        self.assertEqual(sales['tvq'],200)
        self.assertEqual(sales['total'],2301)
        self.assertEqual(sales['cash'],1150)
        self.assertEqual(sales['card'],1150)
        self.assertEqual(sales['cash_rounding'],-1)
        self.assertEqual(sales['test_count'],1)
        html=response.get_data(as_text=True)
        self.assertEqual(html.count('data-receipt-copy='),3)
        self.assertIn('Imprimer</button>',html)
        self.assertIn('Factures Square en mode test exclues',html)
        self.assertIn('100,00',html)
        self.assertIn('23,01',html)
        self.assertNotIn('999,99',html)
        self.assertNotIn('Previous intake',html)
        self.assertNotIn('=unsafe',html)
        self.assertIn('ne constitue pas un relevé des encaissements',html)

    def test_print_link_always_identifies_the_anchor_day_instead_of_printing_a_month(self):
        response,context=self.page('/reports?period=month&date=2026-10-01')
        self.assertIn('date=2026-10-01',context['print_url'])
        self.assertIn('Rapport quotidien du',response.get_data(as_text=True))
        _,printed=self.page(context['print_url']+'&period=month')
        self.assertEqual(printed['report']['returned_amount'],10000)
        self.assertEqual(printed['day'].isoformat(),'2026-10-01')
        self.assertIn('period=day',printed['back_url'])

    def test_paper_sizes_empty_days_default_day_and_english(self):
        for width in ('56','58','80'):
            response,context=self.page('/reports/print?date=2026-10-11&paper='+width)
            self.assertIn(f'data-paper="{width}"',response.get_data(as_text=True))
            self.assertEqual(context['report']['returned'],0)
            self.assertEqual(context['sales']['count'],0)
        _,context=self.page('/reports/print')
        self.assertEqual(context['day'].isoformat(),'2026-10-11')
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        response,_=self.page('/reports/print?date=2026-10-01&paper=58')
        html=response.get_data(as_text=True)
        self.assertIn('Daily report',html)
        self.assertIn('Accessory invoice details' if 'FA-' in html else 'Daily accessory invoices',html)
        self.assertIn('Oct 01, 2026',html)
        self.assertIn('Internal document.',html)
        self.assertIn('Print</button>',html)

    def test_invalid_paper_dates_and_future_are_rejected_without_mutation(self):
        with self.app.app_context():
            before=[tuple(row) for row in get_db().execute('SELECT * FROM repairs ORDER BY id')]
        for query in ('date=invalid','date=2026-02-30','date=2026-1-01','date=1899-12-31',
                      'date=2026-10-12','date=','paper=a4','paper=57'):
            with self.subTest(query=query):
                self.assertEqual(self.client.get('/reports/print?'+query).status_code,400)
        with self.app.app_context():
            after=[tuple(row) for row in get_db().execute('SELECT * FROM repairs ORDER BY id')]
        self.assertEqual(after,before)


class DailyReportReceiptPermissionsTests(unittest.TestCase):
    setUp=account_fixtures.AccountTests.setUp
    tearDown=account_fixtures.AccountTests.tearDown
    post=account_fixtures.AccountTests.post
    bootstrap=account_fixtures.AccountTests.bootstrap
    create_member=account_fixtures.AccountTests.create_member
    login=account_fixtures.AccountTests.login
    member=account_fixtures.AccountTests.member

    def test_reports_permission_and_customer_isolation_apply_to_print_route(self):
        self.bootstrap()
        self.assertEqual(self.client.get('/reports/print').status_code,200)
        for role in ('front_desk','manager','technician'):
            client=self.member(role,role)
            self.assertEqual(client.get('/reports/print').status_code,403 if role=='technician' else 200)
        anonymous=self.app.test_client()
        self.assertEqual(anonymous.get('/reports/print').status_code,302)
        with self.client.session_transaction() as saved:
            saved['customer_mode']=True
        response=self.client.get('/reports/print')
        self.assertEqual(response.status_code,302)
        self.assertIn('/intake',response.location)


if __name__=='__main__':
    unittest.main()
