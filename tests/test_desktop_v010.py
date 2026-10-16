import unittest
from html.parser import HTMLParser

import test_app
from montek.db import get_db


class DesktopNavigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.aside = False
        self.current = None
        self.links = []
        self.tools = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'aside' and values.get('class') == 'sidebar':
            self.aside = True
        if tag == 'a':
            self.current = {'href': values.get('href'), 'text': '',
                            'class': values.get('class', ''),
                            'current': values.get('aria-current'),
                            'sidebar': self.aside}

    def handle_data(self, text):
        if self.current is not None:
            self.current['text'] += text

    def handle_endtag(self, tag):
        if tag == 'a' and self.current is not None:
            if self.current['sidebar'] and 'brand' not in self.current['class']:
                self.links.append(self.current)
            if self.current['class'] == 'tool-card':
                self.tools.append(self.current)
            self.current = None
        if tag == 'aside':
            self.aside = False


class DesktopV010Tests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def navigation(self, path):
        response = self.case.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        parser = DesktopNavigation()
        parser.feed(response.get_data(as_text=True))
        return parser

    def language(self, value):
        with self.case.app.app_context():
            get_db().execute("UPDATE settings SET value=? WHERE key='ui_language'", (value,))
            get_db().commit()

    def test_six_desktop_categories_in_order_and_secondary_tools_still_available(self):
        expected_links = ['/', '/repairs', '/prices/scan', '/tasks', '/tools', '/settings']
        for language, labels in (
            ('fr', ['Vue d’ensemble', 'Appareils', 'Scan prix', 'Tâches', 'Tous les outils', 'Réglages']),
            ('en', ['Overview', 'Devices', 'Price scan', 'Tasks', 'All tools', 'Settings']),
        ):
            with self.subTest(language=language):
                self.language(language)
                nav = self.navigation('/tools')
                self.assertEqual([link['href'] for link in nav.links], expected_links)
                self.assertEqual([link['text'] for link in nav.links], labels)
                tools = {link['href'] for link in nav.tools}
                for url in ('/diagnostics', '/calendar', '/qr',
                            '/stock', '/clients', '/reports', '/settings'):
                    self.assertIn(url, tools)
                self.assertNotIn('/intakes', tools, 'The client form stays only in the header')
                self.assertFalse({'/accounts', '/database', '/daily', '/messages', '/prices/catalog'} & tools)

    def test_active_category_follows_primary_and_secondary_pages(self):
        for path, expected in (
            ('/', '/'), ('/repairs', '/repairs'), ('/repairs/new', '/repairs'),
            ('/repairs/1', '/repairs'), ('/repairs/1/diagnosis', '/repairs'),
            ('/prices/scan', '/prices/scan'), ('/tasks', '/tasks'), ('/settings', '/settings'),
            ('/tools', '/tools'), ('/prices/catalog', '/tools'), ('/clients', '/tools'),
            ('/clients/1', '/tools'), ('/stock', '/tools'), ('/reports', '/tools'),
            ('/diagnostics', '/tools'),
            ('/calendar', '/tools'), ('/qr', '/tools'), ('/messages', '/tools'),
        ):
            with self.subTest(path=path):
                links = self.navigation(path).links
                active = [link for link in links if 'active' in link['class'].split()]
                self.assertEqual([link['href'] for link in active], [expected])
                self.assertEqual(active[0]['current'], 'page')

    def test_theme_resolves_before_styles_in_staff_and_client_forms(self):
        staff = self.case.client.get('/repairs/new').get_data(as_text=True)
        self.case.start_customer()
        customer = self.case.client.get('/intake').get_data(as_text=True)
        for page in (staff, customer):
            with self.subTest(client=page is customer):
                init = '/static/js/theme-init.js?v=0.27'
                self.assertIn('<script src="' + init + '"></script>', page)
                self.assertLess(page.index(init), page.index('rel="stylesheet"'))
                self.assertIn('/static/css/app.css?v=0.19', page)


if __name__ == '__main__':
    unittest.main()
