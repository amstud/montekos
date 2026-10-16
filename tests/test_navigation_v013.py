import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from werkzeug.security import generate_password_hash

from montek import create_app
from montek.auth import PASSWORD_METHOD
from montek.db import get_db


class ParsedNavigation(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.nav_class = None
        self.dialogs = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'nav':
            self.nav_class = attrs.get('class', '')
        elif tag == 'a':
            self.links.append({**attrs, 'nav': self.nav_class})
        elif tag == 'dialog':
            self.dialogs.append(attrs)

    def handle_endtag(self, tag):
        if tag == 'nav':
            self.nav_class = None


class NavigationV013Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({'TESTING': True, 'AUTH_REQUIRED': True, 'SECRET_KEY': 'navigation-test',
                               'DATABASE': str(Path(self.temp.name) / 'test.sqlite'),
                               'UPLOAD_FOLDER': str(Path(self.temp.name) / 'photos')})
        with self.app.app_context():
            db = get_db()
            for username, role in (('administrator', 'admin'), ('technician', 'technician')):
                db.execute('''INSERT INTO users(name,username,email,password_hash,role,active,created_at,updated_at)
                    VALUES(?,?,?,?,?,1,?,?)''', (username, username, username + '@example.test',
                    generate_password_hash('navigation-password', method=PASSWORD_METHOD), role,
                    '2026-10-10T10:00:00-04:00', '2026-10-10T10:00:00-04:00'))
            db.commit()

    def tearDown(self):
        self.temp.cleanup()

    def login(self, username):
        client = self.app.test_client()
        client.get('/account/login')
        with client.session_transaction() as session:
            csrf = session['csrf_token']
        response = client.post('/account/login', data={'identifier': username, 'password': 'navigation-password',
                                                     'csrf_token': csrf})
        self.assertEqual(response.status_code, 302)
        return client

    def test_tools_button_is_in_top_right_and_not_bottom_with_no_script_fallback(self):
        html = self.login('administrator').get('/').get_data(as_text=True)
        nav = ParsedNavigation(html)
        toggle = next(link for link in nav.links if 'header-tools-toggle' in link.get('class', '').split())
        self.assertEqual(toggle['href'], '/tools')
        self.assertEqual(toggle['role'], 'button')
        self.assertEqual(toggle['aria-controls'], 'tools-drawer')
        self.assertEqual(toggle['aria-haspopup'], 'dialog')
        self.assertEqual(toggle['aria-expanded'], 'false')
        self.assertLess(html.index('class="top-actions"'), html.index('header-tools-toggle'))
        self.assertLess(html.index('data-open-search'), html.index('header-tools-toggle'))
        self.assertEqual(toggle['aria-label'], 'Ouvrir les outils')
        bottom = [link['href'] for link in nav.links if link['nav'] == 'bottom-nav']
        self.assertEqual(bottom, ['/', '/repairs', '/prices/scan', '/tasks'])
        drawer = next(dialog for dialog in nav.dialogs if dialog['id'] == 'tools-drawer')
        self.assertEqual(drawer['aria-labelledby'], 'tools-drawer-title')
        self.assertIn('/static/js/navigation.js?v=0.27', html)

    def test_technician_has_workshop_tools_but_no_prices_or_administration(self):
        client = self.login('technician')
        for path in ('/', '/tools', '/tasks'):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                nav = ParsedNavigation(response.get_data(as_text=True))
                hrefs = {link['href'] for link in nav.links}
                self.assertTrue({'/repairs', '/tasks', '/qr', '/clients'} <= hrefs)
                if path in ('/', '/tasks'):
                    self.assertIn('/daily', hrefs)
                self.assertFalse({'/prices/scan', '/prices/catalog', '/accounts', '/settings', '/reports', '/database'} & hrefs)
                bottom = [link['href'] for link in nav.links if link['nav'] == 'bottom-nav']
                self.assertEqual(bottom, ['/', '/repairs', '/tasks'])
        for path in ('/prices/scan', '/prices/catalog'):
            self.assertEqual(client.get(path).status_code, 403)

    def test_drawer_and_tools_page_share_same_allowed_destinations(self):
        client = self.login('administrator')
        nav = ParsedNavigation(client.get('/tools').get_data(as_text=True))
        drawer = {link['href'] for link in nav.links if 'drawer-tool' in link.get('class', '').split()}
        cards = {link['href'] for link in nav.links if link.get('class') == 'tool-card'}
        self.assertEqual(drawer, cards)
        self.assertTrue({'/stock', '/settings', '/reports', '/diagnostics'} <= drawer)
        self.assertFalse({'/prices/catalog', '/accounts', '/database', '/messages', '/daily'} & drawer)
        self.assertNotIn('/intakes', drawer)

    def test_customer_mode_has_no_drawer_or_workshop_links(self):
        client = self.login('administrator')
        client.get('/intakes')
        with client.session_transaction() as session:
            csrf = session['csrf_token']
        self.assertEqual(client.post('/intake/start', data={'kind': 'intake', 'csrf_token': csrf}).status_code, 302)
        response = client.get('/intake')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertNotIn('id="tools-drawer"', html)
        self.assertNotIn('data-tools-open', html)
        self.assertNotIn('/prices/scan', html)


if __name__ == '__main__':
    unittest.main()
