import unittest
import test_app
from montek import create_app
from montek.db import get_db
from montek.services import one


class InterfaceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.case=test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_collected_devices_are_grouped_after_active_devices_and_filterable(self):
        case=self.case
        case.post('/repairs/new',{'client':'Sam','brand':'Lenovo','model':'Active device',
            'device_type':'laptop','problem':'Écran','due':'2030-01-01','location':'B2'})
        case.add_item();case.post('/repairs/1/approve')
        case.post('/repairs/1/status',{'status':'Remis','expected_status':'En réparation',
            'final_price':'190','confirm_handover':'yes'})
        html=case.client.get('/repairs').get_data(as_text=True)
        active=html.index('id="active-repairs-heading"')
        collected=html.index('id="handed-over-heading"')
        self.assertLess(active,html.index('Active device'))
        self.assertLess(html.index('Active device'),collected)
        self.assertLess(collected,html.index('Dell XPS'))
        self.assertIn('190,00 $',html)
        filtered=case.client.get('/repairs?status=Remis').get_data(as_text=True)
        self.assertIn('Dell XPS',filtered)
        self.assertNotIn('Active device',filtered)

    def test_private_pages_and_summaries_are_not_stored_in_http_caches(self):
        for page in ('/intakes','/repairs/1/summary','/tasks','/repairs'):
            response=self.case.client.get(page)
            self.assertEqual(response.headers['Cache-Control'],'private, no-store')

    def test_v05_task_and_intake_columns_upgrade_without_losing_existing_fields(self):
        case=self.case
        case.post('/tasks',{'title':'Rappeler','created_by':'Nora','owner':'Sam',
            'due':'2030-01-01','priority':'normal'})
        code=case.start_customer()
        case.post('/intake',case.customer_data('staff'))
        case.post('/intake/exit',{'return_code':code})
        with case.app.app_context():
            before=dict(one('intakes',1))
            db=get_db()
            # Build a v0.5-shaped temporary database from a populated current one.
            db.execute('ALTER TABLE intakes DROP COLUMN photo')
            db.execute('ALTER TABLE tasks DROP COLUMN created_by')
            db.commit()
        restarted=create_app({**case.app.config,'TESTING':True,'SECRET_KEY':'test'})
        with restarted.app_context():
            intake=one('intakes',1)
            self.assertEqual(intake['received_at'],before['received_at'])
            self.assertEqual(intake['acceptance_signature'],before['acceptance_signature'])
            self.assertEqual(intake['photo'],'')
            task=one('tasks',1)
            self.assertEqual((task['title'],task['owner'],task['created_by']),('Rappeler','Sam',''))


if __name__=='__main__':
    unittest.main()
