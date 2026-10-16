import smtplib
import unittest
from unittest.mock import patch

from montek.auth import mail_summary
from montek.db import get_db
from tests import test_auth_v012 as legacy
from tests.test_navigation_v013 import ParsedNavigation


class AuthenticationNavigationV015Tests(unittest.TestCase):
    setUp = legacy.AccountTests.setUp
    tearDown = legacy.AccountTests.tearDown
    post = legacy.AccountTests.post
    bootstrap = legacy.AccountTests.bootstrap
    create_member = legacy.AccountTests.create_member
    member = legacy.AccountTests.member
    login = legacy.AccountTests.login
    user = legacy.AccountTests.user
    edit = legacy.AccountTests.edit

    def configure(self):
        self.app.config.update(RESET_MAIL_ASYNC=False, MAIL_SETTINGS={
            "host": "smtp.gmail.com", "port": "587", "security": "starttls",
            "username": "workshop@example.test", "password": "mock-app-password",
            "sender": "workshop@example.test", "public_url": "https://montek.os:8443"})

    def new_repair(self):
        self.assertEqual(self.post("/repairs/new", {"client": "Customer test", "model": "iPhone 14",
            "problem": "Screen test", "location": "Shelf A", "due": "2030-01-01"}).status_code, 302)
        with self.app.app_context():
            return get_db().execute("SELECT max(id) FROM repairs").fetchone()[0]

    def test_technician_cannot_create_client_intake_or_device_on_server(self):
        self.bootstrap()
        tech = self.member()
        for path in ("/repairs/new", "/intakes", "/intakes/1/complete", "/intake"):
            with self.subTest(path=path):
                self.assertEqual(tech.get(path).status_code, 403)
                if path != "/intakes":
                    self.assertEqual(self.post(path, client=tech).status_code, 403)
        self.assertEqual(self.post("/intake/start", {"kind": "intake"}, client=tech).status_code, 403)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM repairs").fetchone()[0], 0)
            self.assertEqual(get_db().execute("SELECT count(*) FROM intakes").fetchone()[0], 0)
        for path in ("/", "/repairs", "/diagnostics", "/tools"):
            html = tech.get(path).get_data(as_text=True)
            self.assertNotIn('class="header-client"', html)
            self.assertNotIn('href="/repairs/new"', html)
            self.assertNotIn('href="/intakes"', html)

    def test_technician_can_open_exit_signature_and_return_directly_to_device(self):
        self.bootstrap()
        repair_id = self.new_repair()
        tech = self.member()
        self.assertEqual(tech.get(f"/repairs/{repair_id}/signatures").status_code, 200)
        response = self.post("/intake/start", {"kind": "exit", "repair_id": str(repair_id)}, client=tech)
        self.assertEqual(response.location, "/intake/handover")
        self.assertEqual(tech.get(response.location).status_code, 200)
        self.assertEqual(tech.get("/intake").location, "/intake/handover")
        self.assertEqual(self.post("/intake/exit", {"return_code": "12468"}, client=tech).status_code, 422)
        response = self.post("/intake/exit", {"return_code": "9030"}, client=tech)
        self.assertEqual(response.location, f"/repairs/{repair_id}")
        self.assertEqual(tech.get(response.location).status_code, 200)
        self.assertEqual(tech.get("/intakes").status_code, 403)

    def test_drawer_has_stock_first_reports_last_and_administration_in_settings(self):
        self.bootstrap()
        html = self.client.get("/tools").get_data(as_text=True)
        nav = ParsedNavigation(html)
        tools = [link["href"] for link in nav.links if link.get("nav") == "drawer-tools"]
        self.assertEqual(tools, ["/stock", "/diagnostics", "/calendar", "/qr", "/clients", "/closing-notes", "/settings", "/reports"])
        self.assertNotIn("/accounts", tools)
        self.assertNotIn("/database", tools)
        self.assertLess(html.index('class="topbar-logo"'), html.index('header-tools-toggle'))
        self.assertLess(html.index('data-open-search'), html.index('header-tools-toggle'))
        self.assertIn('aria-label="Montek OS"', html)
        settings = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('class="settings-management-grid"', settings)
        self.assertIn('href="/accounts"', settings)
        self.assertIn('href="/database"', settings)
        self.assertIn('href="/accounts/mail"', settings)
        self.assertIn("Non configuré", settings)
        for path in ("/accounts", "/accounts/mail", "/database"):
            page = self.client.get(path).get_data(as_text=True)
            self.assertIn('href="/settings" class="active" aria-current="page"', page)

    def test_mobile_drawer_logout_is_clear_post_only_and_invalidates_session(self):
        self.bootstrap()
        for client in (self.client, self.member()):
            page = client.get("/").get_data(as_text=True)
            drawer = page.split('id="tools-drawer"', 1)[1].split("</dialog>", 1)[0]
            self.assertIn('class="drawer-logout"', drawer)
            self.assertIn('action="/account/logout"', drawer)
            self.assertIn('name="csrf_token"', drawer)
            self.assertIn("Se déconnecter", drawer)
            self.assertEqual(client.get("/account/logout").status_code, 405)
            self.assertEqual(client.post("/account/logout", data={}).status_code, 400)
            self.assertEqual(self.post("/account/logout", client=client).location, "/account/login")
            self.assertEqual(client.get("/repairs").status_code, 302)

    def test_unconfigured_recovery_shows_blocker_without_pretending_to_send(self):
        self.bootstrap()
        self.create_member()
        public = self.app.test_client()
        page = public.get("/account/forgot").get_data(as_text=True)
        self.assertIn("La récupération par courriel n’est pas configurée", page)
        self.assertIn('disabled', page)
        with patch("montek.auth._send_reset_email") as sender:
            known = self.post("/account/forgot", {"email": "tech@example.test"}, client=public)
            unknown = self.post("/account/forgot", {"email": "unknown@example.test"}, client=public)
            self.assertEqual(known.location, unknown.location)
            self.assertEqual(known.location, "/account/forgot")
            sender.assert_not_called()
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)
            get_db().execute("UPDATE users SET email='' WHERE username='admin'")
            get_db().commit()
            summary = mail_summary()
            self.assertFalse(summary["ready"])
            self.assertEqual(summary["missing_emails"], 1)
        admin_page = self.client.get("/accounts/mail").get_data(as_text=True)
        self.assertIn("Adresse Gmail", admin_page)
        self.assertIn("Mot de passe d’application Gmail", admin_page)
        self.assertIn("Adresse HTTPS de Montek OS", admin_page)
        self.assertIn('href="/accounts"', admin_page)
        self.assertNotIn('value="https://montek.os', admin_page)

    def test_connection_check_is_admin_csrf_guarded_tls_authenticated_and_sends_nothing(self):
        self.bootstrap()
        tech = self.member()
        self.configure()
        self.assertEqual(self.post("/accounts/mail/check", client=tech).status_code, 403)
        self.assertEqual(self.client.post("/accounts/mail/check").status_code, 400)
        with patch("montek.auth.smtplib.SMTP") as transport:
            self.assertEqual(self.post("/accounts/mail/check").location, "/accounts/mail")
            smtp = transport.return_value.__enter__.return_value
            smtp.send_message.assert_not_called()
            methods = [call[0] for call in smtp.method_calls]
            self.assertLess(methods.index("starttls"), methods.index("login"))
            self.assertTrue(smtp.starttls.call_args.kwargs["context"].check_hostname)
        with self.app.app_context():
            self.assertEqual(mail_summary()["check_status"], "verified")
            self.assertIsNotNone(mail_summary()["check_at"])
            self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)
        page = self.client.get("/accounts/mail").get_data(as_text=True)
        self.assertIn("Connexion Gmail vérifiée", page)
        self.assertNotIn("mock-app-password", page)

    def test_smtp_diagnostics_are_actionable_without_exposing_secrets(self):
        self.bootstrap()
        self.configure()
        for failure, expected in ((smtplib.SMTPAuthenticationError(535, b"private transport detail"), "Google a refusé la connexion"),
                                  (OSError("private transport detail"), "Impossible de joindre le serveur de courriel")):
            with patch("montek.auth.smtplib.SMTP", side_effect=failure):
                self.assertEqual(self.post("/accounts/mail/check").status_code, 302)
            page = self.client.get("/accounts/mail").get_data(as_text=True)
            self.assertIn(expected, page)
            self.assertNotIn("private transport detail", page)
            self.assertNotIn("mock-app-password", page)

    def test_configured_public_recovery_is_generic_for_missing_account_and_real_delivery_failure(self):
        self.bootstrap()
        self.create_member()
        self.configure()
        public = self.app.test_client()
        public.get("/account/forgot")
        with patch("montek.auth._send_reset_email", side_effect=OSError("hidden SMTP detail")):
            known = self.post("/account/forgot", {"email": "tech@example.test"}, client=public)
            unknown = self.post("/account/forgot", {"email": "missing@example.test"}, client=public)
            self.assertEqual(known.location, unknown.location)
            self.assertEqual(known.location, "/account/forgot?sent=1")
        with self.app.app_context():
            self.assertEqual(mail_summary()["last_status"], "failed")
            self.assertIsNotNone(mail_summary()["last_at"])
            self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)
        page = self.client.get("/accounts/mail").get_data(as_text=True)
        self.assertIn("Le dernier envoi a échoué", page)
        self.assertNotIn("hidden SMTP detail", page)


if __name__ == "__main__":
    unittest.main()
