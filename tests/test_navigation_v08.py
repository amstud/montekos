import unittest
from html.parser import HTMLParser

import test_app


class Navigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.links = []
        self.bottom = False
        self.bottom_links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'nav' and values.get('class') == 'bottom-nav':
            self.bottom = True
        if tag == 'a':
            self.current = {'href': values.get('href'), 'text': '', 'class': values.get('class', '')}

    def handle_data(self, text):
        if self.current is not None:
            self.current['text'] += text

    def handle_endtag(self, tag):
        if tag == 'a' and self.current is not None:
            self.links.append(self.current)
            if self.bottom:
                self.bottom_links.append(self.current)
            self.current = None
        if tag == 'nav':
            self.bottom = False


class NavigationV08Tests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_intake_is_only_in_header_and_price_scan_replaces_bottom_shortcut(self):
        for path in ('/', '/tools', '/prices/scan'):
            with self.subTest(path=path):
                response = self.case.client.get(path)
                self.assertEqual(response.status_code, 200)
                nav = Navigation()
                nav.feed(response.get_data(as_text=True))
                client_links = [link for link in nav.links if link['href'] == '/intakes']
                self.assertEqual(len(client_links), 1)
                self.assertEqual(client_links[0]['class'], 'header-client')
                self.assertEqual([link['text'] for link in nav.bottom_links],
                                 ['Accueil', 'Appareils', 'Scan prix', 'Tâches'])
                self.assertEqual(nav.bottom_links[2]['href'], '/prices/scan')

    def test_photo_scripts_use_current_version_in_staff_and_client_pages(self):
        html = self.case.client.get('/repairs/new').get_data(as_text=True)
        self.assertIn('/static/js/photos.js?v=0.27', html)
        self.case.start_customer()
        html = self.case.client.get('/intake').get_data(as_text=True)
        self.assertIn('/static/js/photos.js?v=0.27', html)

    def test_lan_pin_and_fixed_workshop_return_code_are_independent(self):
        self.case.app.config['LAN_PIN'] = '12468'
        client = self.case.app.test_client()
        self.assertEqual(client.get('/').status_code, 302)
        html = client.get('/login').get_data(as_text=True)
        self.assertIn('name="pin"', html)
        with client.session_transaction() as session:
            token = session['csrf_token']
        self.assertEqual(client.post('/login', data={'pin': 'wrong', 'csrf_token': token}).status_code, 200)
        self.assertEqual(client.post('/login', data={'pin': '12468', 'csrf_token': token}).status_code, 302)
        self.assertEqual(client.get('/prices/scan').status_code, 200)
        client.post('/intake/start', data={'kind': 'intake', 'csrf_token': token})
        self.assertEqual(client.get('/prices/scan').status_code, 302)
        response = client.post('/intake/exit', data={'return_code': '9030', 'csrf_token': token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get('/prices/scan').status_code, 200)

    def test_camera_return_checks_session_without_exposing_workshop_information(self):
        response = self.case.client.get('/session-state')
        self.assertEqual(response.get_json(), {'staff': True})
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.case.start_customer()
        self.assertEqual(self.case.client.get('/session-state').get_json(),
                         {'staff': False, 'target': '/intake'})
        self.case.post('/intake', self.case.customer_data())
        self.assertEqual(self.case.client.get('/session-state').get_json(),
                         {'staff': False, 'target': '/intake/receipt'})
        self.case.app.config['LAN_PIN'] = '12468'
        locked_client = self.case.app.test_client()
        self.assertEqual(locked_client.get('/session-state').get_json(),
                         {'staff': False, 'target': '/login'})


if __name__ == '__main__':
    unittest.main()

