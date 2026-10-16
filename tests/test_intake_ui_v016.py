import unittest
import test_app
from montek.db import get_db
from montek.services import one


class IntakeDeviceFlowTests(unittest.TestCase):
    def setUp(self):
        self.case=test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def customer_data(self,completion="customer"):
        return {**self.case.customer_data(completion),"photo":self.case.photo_upload(),
                "diagnostic_consent":"1",**{"policy_"+str(index):"1" for index in range(1,5)}}

    def test_customer_retry_keeps_device_problem_and_signature(self):
        case=self.case
        case.start_customer()
        data={**self.customer_data(), 'device_type':'phone','model':'Moto G', 'brand':'',
              'problem':'Ne charge pas\nDétail libre : uniquement avec un câble précis.'}
        response=case.post('/intake',data)
        self.assertEqual(response.status_code,422)
        html=response.get_data(as_text=True)
        self.assertIn('value="phone" data-intake-required  checked',html)
        self.assertIn('Détail libre : uniquement avec un câble précis.',html)
        self.assertIn('data-signature-value',html)
        self.assertIn('id="i-phone"',html)
        self.assertIn('data-intake-symptom="Ne charge pas"',html)
        with case.app.app_context():
            self.assertEqual(get_db().execute('SELECT COUNT(*) FROM intakes').fetchone()[0],0)

    def test_staff_completion_preserves_client_signature_and_free_problem(self):
        case=self.case
        code=case.start_customer()
        data=self.customer_data('staff')
        for key in ('device_type','brand','model','problem','serial','accessories'):
            data.pop(key)
        self.assertEqual(case.post('/intake',data).status_code,302)
        self.assertEqual(case.post('/intake/exit',{'return_code':code}).status_code,302)
        self.assertEqual(case.client.get('/intakes/1/complete').status_code,200)
        problem='Écran / affichage\nLe défaut apparaît seulement à chaud.'
        response=case.post('/intakes/1/complete',{'device_type':'laptop','brand':'Dell','model':'XPS 13',
            'problem':problem,'location':'B2','due':'2030-01-01'})
        self.assertEqual(response.status_code,302)
        with case.app.app_context():
            repair=one('repairs',2)
            self.assertEqual(repair['problem'],problem)
            self.assertEqual(repair['acceptance_signature'],one('intakes',1)['acceptance_signature'])
            self.assertEqual(repair['device_type'],'laptop')

    def test_english_customer_presets_are_translated_and_form_is_scoped(self):
        case=self.case
        case.post('/settings',{'shop':'Montek','hourly_rate':'75','tps':'5','tvq':'9.975','language':'fr','ui_language':'en'})
        case.start_customer()
        html=case.client.get('/intake').get_data(as_text=True)
        self.assertIn('Common problems',html)
        self.assertIn('Battery drains quickly',html)
        self.assertIn('Describe the problem or choose an option above.',html)
        self.assertNotIn('data-tools-open',html)
        self.assertNotIn('href="/accounts"',html)


if __name__=='__main__':
    unittest.main()
