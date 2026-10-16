import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from werkzeug.security import check_password_hash, generate_password_hash

from montek import create_app
from montek.auth import PASSWORD_METHOD, ROLE_LABELS, _send_reset_email, init_default_accounts
from montek.db import get_db
from tests import test_auth_v012 as legacy


class RecoveryTests(unittest.TestCase):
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

    def forgot(self, email="tech@example.test", client=None):
        client = client or self.app.test_client()
        client.get("/account/forgot")
        return self.post("/account/forgot", {"email": email}, client=client)

    def request_link(self):
        self.configure()
        with patch("montek.auth._send_reset_email") as sender:
            self.assertEqual(self.forgot().status_code, 302)
        self.assertEqual(sender.call_count, 1)
        link = sender.call_args.args[2]
        self.assertTrue(link.startswith("https://montek.os:8443/account/reset/"))
        return urlsplit(link).path

    def test_email_is_required_when_creating_or_editing_a_member(self):
        self.bootstrap()
        self.assertEqual(self.post("/accounts", {"name": "Member", "username": "member", "role": "technician", "password": "member-password"}).status_code, 422)
        self.create_member()
        self.assertEqual(self.edit("tech", email="").status_code, 422)
        self.assertEqual(self.edit("admin", email="").status_code, 302)

    def test_four_roles_and_every_price_scan_endpoint_is_denied_for_technician(self):
        self.bootstrap()
        tech = self.member()
        self.assertEqual(set(ROLE_LABELS), {"admin", "manager", "front_desk", "technician"})
        with self.app.test_request_context("/"):
            from montek.auth import endpoint_permission
            endpoints = [rule.endpoint for rule in self.app.url_map.iter_rules() if rule.endpoint.startswith("price_scan.")]
            self.assertGreater(len(endpoints), 5)
            self.assertTrue(all(endpoint_permission(endpoint) == "price.scan" for endpoint in endpoints))
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint.startswith("price_scan.") and "<" not in rule.rule:
                if "GET" in rule.methods:
                    self.assertEqual(tech.get(rule.rule).status_code, 403, rule.endpoint)
                if "POST" in rule.methods:
                    self.assertEqual(self.post(rule.rule, client=tech).status_code, 403, rule.endpoint)
        self.assertNotIn("Scan prix".encode(), tech.get("/").data)

    def test_gmail_configuration_is_admin_only_and_never_sends_when_saved(self):
        self.bootstrap()
        tech = self.member()
        self.assertEqual(tech.get("/accounts/mail").status_code, 403)
        self.assertEqual(self.post("/accounts/mail", {}, client=tech).status_code, 403)
        data = {"host": "smtp.gmail.com", "port": "587", "security": "starttls",
                "username": "atelier@example.test", "sender": "atelier@example.test",
                "password": "abcd efgh ijkl mnop", "public_url": "https://montek.os:8443"}
        with patch("montek.auth.smtplib.SMTP") as smtp:
            response = self.post("/accounts/mail", data)
            self.assertEqual(response.status_code, 302)
            smtp.assert_not_called()
        path = Path(self.config["DATABASE"]).parent / "mail-settings.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["password"], "abcdefghijklmnop")
        page = self.client.get("/accounts/mail")
        self.assertIn("Configuré".encode(), page.data)
        self.assertNotIn(b"abcdefghijklmnop", page.data)
        self.assertEqual(self.post("/accounts/mail", {**data, "password": ""}).status_code, 302)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["password"], saved["password"])

    def test_mail_configuration_rejects_unsafe_urls_and_plaintext_transport(self):
        self.bootstrap()
        self.configure()
        valid = self.app.config["MAIL_SETTINGS"]
        for change in [{"public_url": "http://montek.os"}, {"public_url": "https://evil.test@montek.os"},
                       {"public_url": "https://montek.os/account/reset"}, {"public_url": "https://montek.os?next=evil"},
                       {"host": "smtp.gmail.com\r\nBad: test"}, {"security": "none"}, {"sender": "bad\n@example.test"}]:
            self.assertEqual(self.post("/accounts/mail", {**valid, **change}).status_code, 422)
        self.assertFalse((Path(self.config["DATABASE"]).parent / "mail-settings.json").exists())

    def test_recovery_is_public_csrf_protected_and_does_not_enumerate_accounts(self):
        self.bootstrap()
        self.create_member()
        self.configure()
        fresh = self.app.test_client()
        self.assertEqual(fresh.get("/account/forgot").status_code, 200)
        self.assertEqual(fresh.post("/account/forgot", data={"email": "tech@example.test"}).status_code, 400)
        with patch("montek.auth._send_reset_email") as sender:
            known = self.forgot()
            absent = self.forgot("unknown@example.test")
        self.assertEqual(known.location, absent.location)
        self.assertEqual(sender.call_count, 1)
        self.assertNotIn("tech@example.test".encode(), known.data)

    def test_email_change_or_deactivation_before_issuance_never_sends_to_old_address(self):
        self.bootstrap()
        self.create_member()
        self.configure()
        for change in ("email", "active"):
            with self.subTest(change=change):
                with self.app.app_context():
                    connection = get_db()
                    connection.execute("UPDATE users SET active=1,email='tech@example.test' WHERE username='tech'")
                    connection.commit()

                def administrator_change_before_issuance(values):
                    connection = get_db()
                    if change == "email":
                        connection.execute("UPDATE users SET email='new@example.test',auth_version=auth_version+1 WHERE username='tech'")
                    else:
                        connection.execute("UPDATE users SET active=0,auth_version=auth_version+1 WHERE username='tech'")
                    connection.commit()
                    return True

                with patch("montek.auth._mail_ready", side_effect=administrator_change_before_issuance), patch("montek.auth._send_reset_email") as sender:
                    self.assertEqual(self.forgot().status_code, 302)
                    sender.assert_not_called()
                with self.app.app_context():
                    self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)

    def test_token_is_hashed_expires_single_use_and_revokes_old_sessions(self):
        self.bootstrap()
        tech = self.member()
        path = self.request_link()
        token = path.rsplit("/", 1)[1]
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM password_reset_tokens").fetchone()
            self.assertEqual(row["token_hash"], hashlib.sha256(token.encode()).hexdigest())
            self.assertNotIn(token, str(dict(row)))
            self.assertEqual(row["expires_at"] - row["created_at"], 1800)
        fresh = self.app.test_client()
        response = fresh.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.post(path, {"password": "new-tech-password", "password_confirm": "new-tech-password"}, client=fresh).status_code, 302)
        self.assertEqual(fresh.get(path).status_code, 410)
        self.assertEqual(self.post(path, {"password": "another-password", "password_confirm": "another-password"}, client=fresh).status_code, 410)
        self.assertEqual(tech.get("/tasks").status_code, 302)
        self.assertEqual(self.login("tech", "member-passphrase", tech).status_code, 401)
        self.assertEqual(self.login("tech", "new-tech-password", tech).status_code, 302)

    def test_expired_and_malformed_reset_links_are_rejected(self):
        self.bootstrap()
        self.create_member()
        with patch("montek.auth.time.time", return_value=1000):
            path = self.request_link()
        with patch("montek.auth.time.time", return_value=2800):
            self.assertEqual(self.app.test_client().get(path).status_code, 410)
        self.assertEqual(self.app.test_client().get("/account/reset/not-a-real-token").status_code, 410)

    def test_reset_validation_does_not_consume_a_valid_link(self):
        self.bootstrap()
        self.create_member()
        path = self.request_link()
        fresh = self.app.test_client()
        fresh.get(path)
        self.assertEqual(self.post(path, {"password": "tiny", "password_confirm": "tiny"}, client=fresh).status_code, 422)
        self.assertEqual(fresh.get(path).status_code, 200)
        self.assertEqual(self.post(path, {"password": "valid-password", "password_confirm": "different"}, client=fresh).status_code, 422)
        self.assertEqual(fresh.get(path).status_code, 200)

    def test_new_request_replaces_old_link_and_email_or_password_edit_revokes_links(self):
        self.bootstrap()
        self.create_member()
        first = self.request_link()
        second = self.request_link()
        fresh = self.app.test_client()
        self.assertEqual(fresh.get(first).status_code, 410)
        self.assertEqual(fresh.get(second).status_code, 200)
        self.assertEqual(self.edit("tech", email="updated@example.test").status_code, 302)
        self.assertEqual(fresh.get(second).status_code, 410)

    def test_reset_limits_are_persistent_and_expire_with_generic_responses(self):
        self.bootstrap()
        self.create_member()
        self.configure()
        with patch("montek.auth._send_reset_email") as sender, patch("montek.auth.time.time", return_value=1000):
            for _ in range(5):
                self.assertEqual(self.forgot().status_code, 302)
            self.assertEqual(sender.call_count, 3)
        restarted = create_app(self.config)
        restarted.config.update(RESET_MAIL_ASYNC=False, MAIL_SETTINGS=self.app.config["MAIL_SETTINGS"])
        self.app = restarted
        with patch("montek.auth._send_reset_email") as sender, patch("montek.auth.time.time", return_value=1100):
            self.assertEqual(self.forgot().status_code, 302)
            sender.assert_not_called()
        with patch("montek.auth._send_reset_email") as sender, patch("montek.auth.time.time", return_value=4601):
            self.assertEqual(self.forgot().status_code, 302)
            self.assertEqual(sender.call_count, 1)

    def test_missing_mail_settings_does_not_crash_or_create_a_link(self):
        self.bootstrap()
        self.create_member()
        with patch("montek.auth._send_reset_email") as sender:
            self.assertEqual(self.forgot().status_code, 302)
            sender.assert_not_called()
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)

    def test_smtp_failure_invalidates_link_and_only_admin_sees_delivery_failure(self):
        self.bootstrap()
        self.create_member()
        self.configure()
        with patch("montek.auth._send_reset_email", side_effect=OSError("sensitive transport detail")):
            response = self.forgot()
            self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 0)
        page = self.client.get("/accounts/mail")
        self.assertIn("Le dernier envoi a échoué.".encode(), page.data)
        self.assertNotIn(b"sensitive transport detail", page.data)

    def test_smtp_authentication_and_email_are_sent_only_after_tls(self):
        self.configure()
        values = self.app.config["MAIL_SETTINGS"]
        with patch("montek.auth.smtplib.SMTP") as transport:
            _send_reset_email(values, "tech@example.test", "https://montek.os:8443/account/reset/dummy")
            smtp = transport.return_value.__enter__.return_value
            names = [call[0] for call in smtp.method_calls]
            self.assertLess(names.index("starttls"), names.index("login"))
            self.assertLess(names.index("login"), names.index("send_message"))
            tls = smtp.starttls.call_args.kwargs["context"]
            self.assertTrue(tls.check_hostname)
            message = smtp.send_message.call_args.args[0]
            self.assertEqual(message["To"], "tech@example.test")
            self.assertNotIn(values["password"], message.as_string())
        with patch("montek.auth.smtplib.SMTP_SSL") as transport:
            _send_reset_email({**values, "security": "ssl", "port": "465"}, "tech@example.test", "https://montek.os:8443")
            self.assertTrue(transport.call_args.kwargs["context"].check_hostname)
            transport.return_value.__enter__.return_value.starttls.assert_not_called()


class DefaultAdminTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {"TESTING": True, "AUTH_REQUIRED": True, "DEFAULT_ACCOUNTS": True,
                       "SECRET_KEY": "default-test", "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
                       "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")}

    def tearDown(self):
        self.temp.cleanup()

    def initialized(self):
        app = create_app(self.config)
        with app.app_context():
            init_default_accounts(get_db())
        return app

    def test_new_install_has_active_admin_and_login_accepts_requested_password(self):
        app = self.initialized()
        client = app.test_client()
        self.assertEqual(client.get("/account/login").status_code, 200)
        with client.session_transaction() as saved:
            csrf = saved["csrf_token"]
        self.assertEqual(client.post("/account/login", data={"csrf_token": csrf, "identifier": "admin", "password": "3416"}).status_code, 302)
        self.assertEqual(client.get("/accounts").status_code, 200)
        with app.app_context():
            user = get_db().execute("SELECT * FROM users WHERE username='admin'").fetchone()
            self.assertEqual((user["role"], user["active"]), ("admin", 1))
            self.assertNotEqual(user["password_hash"], "3416")
            self.assertTrue(check_password_hash(user["password_hash"], "3416"))

    def test_upgrade_resets_existing_admin_once_and_preserves_later_password_change(self):
        app = create_app({**self.config, "DEFAULT_ACCOUNTS": False})
        with app.app_context():
            connection = get_db()
            connection.execute("""INSERT INTO users(name,username,email,password_hash,role,active,created_at,updated_at)
                VALUES('admin','admin','admin@example.test',?,'technician',0,'2026-01-01','2026-01-01')""", (generate_password_hash("3146", method=PASSWORD_METHOD),))
            connection.commit()
        app = self.initialized()
        with app.app_context():
            connection = get_db()
            user = connection.execute("SELECT * FROM users WHERE username='admin'").fetchone()
            self.assertTrue(check_password_hash(user["password_hash"], "3416"))
            self.assertEqual((user["active"], user["role"], user["email"]), (1, "admin", "admin@example.test"))
            encoded = generate_password_hash("new-admin-password", method=PASSWORD_METHOD)
            connection.execute("UPDATE users SET password_hash=? WHERE id=?", (encoded, user["id"]))
            connection.commit()
        app = self.initialized()
        with app.app_context():
            self.assertEqual(get_db().execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0], encoded)

    def test_legacy_manager_keeps_role_account_id_and_password(self):
        connection = sqlite3.connect(self.config["DATABASE"])
        schema = (Path(__file__).parents[1] / "montek" / "auth_schema.sql").read_text(encoding="utf-8").replace("('admin','manager','front_desk','technician')", "('admin','manager','technician')")
        connection.executescript(schema)
        connection.execute("""INSERT INTO users(id,name,username,password_hash,role,created_at,updated_at)
            VALUES(70,'Legacy manager','manager',?,'manager','2026-01-01','2026-01-01')""", (generate_password_hash("legacy-password", method=PASSWORD_METHOD),))
        connection.commit()
        connection.close()
        app = self.initialized()
        with app.app_context():
            connection = get_db()
            user = connection.execute("SELECT * FROM users WHERE id=70").fetchone()
            self.assertEqual((user["id"], user["role"], user["auth_version"]), (70, "manager", 1))
            self.assertTrue(check_password_hash(user["password_hash"], "legacy-password"))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE users SET role='invalid' WHERE id=70")
            connection.rollback()

    def test_legacy_testing_and_explicit_skip_do_not_create_admin(self):
        for extra in [{"DEFAULT_ACCOUNTS": False}, {"SKIP_DEFAULT_ACCOUNTS": True}]:
            app = create_app({**self.config, **extra})
            with app.app_context():
                init_default_accounts(get_db())
                self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
