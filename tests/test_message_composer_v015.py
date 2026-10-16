import unittest
from urllib.parse import parse_qs, urlsplit

import test_app
from montek.message_composer import compose_links
from montek.db import get_db


class ComposerTests(unittest.TestCase):
    def test_recipients_and_message_are_encoded_without_extra_headers(self):
        content = 'Bonjour Sam,\nPrêt : 120,00 $ & taxes.\n#10000'
        contact = {'phone': '+1 (514) 555-0100', 'email': 'test+shop@example.test', 'contact': ''}
        links = compose_links(contact, content, 'Prêt\r\nBcc: other@example.test')
        self.assertEqual(urlsplit(links['sms']).path, '+15145550100')
        self.assertEqual(parse_qs(urlsplit(links['sms']).query), {'body': [content]})
        mail = urlsplit(links['mail'])
        self.assertEqual(mail.path, 'test%2Bshop@example.test')
        fields = parse_qs(mail.query)
        self.assertEqual(set(fields), {'subject', 'body'})
        self.assertNotIn('\n', fields['subject'][0])
        self.assertEqual(fields['body'][0], content.replace('\n', '\r\n'))

    def test_missing_or_unsafe_recipients_offer_no_external_link(self):
        for value in ('', 'javascript:alert(1)', 'test@example.test\r\nBcc: other@example.test', 'a@b.test,c@d.test'):
            links = compose_links({'phone': value, 'email': value, 'contact': ''}, 'Test', 'Test')
            self.assertNotIn('sms', links)
            self.assertNotIn('mail', links)

    def test_message_preparation_does_not_mark_client_notified(self):
        case = test_app.MontekTests()
        case.setUp()
        try:
            with case.app.app_context():
                db = get_db()
                db.execute("UPDATE repairs SET status='Prêt',final_price=12000 WHERE id=1")
                db.execute("UPDATE clients SET phone='5145550100',email='test@example.test' WHERE id=1")
                db.commit()
            response = case.client.get('/messages?repair_id=1&kind=pret')
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn('sms:5145550100?body=', html)
            self.assertIn('mailto:test@example.test?subject=', html)
            self.assertIn('pickup_kind=message#pickup-contact-editor', html)
            self.assertIn('120,00 $', html)
            with case.app.app_context():
                self.assertEqual(get_db().execute('SELECT count(*) FROM pickup_contacts').fetchone()[0], 0)
        finally:
            case.tearDown()


if __name__ == '__main__':
    unittest.main()
