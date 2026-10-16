import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash

from montek import create_app
from montek.auth import can, current_user
from montek.db import get_db


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {"TESTING": True, "AUTH_REQUIRED": True, "SKIP_DEFAULT_ACCOUNTS": True, "SECRET_KEY": "account-test",
                       "DATABASE": str(Path(self.temp.name) / "test.sqlite"),
                       "UPLOAD_FOLDER": str(Path(self.temp.name) / "photos")}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.client.get("/account/setup")

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        data = dict(data or {})
        if path == "/repairs/new" and "photo" not in data:
            from PIL import Image
            picture = BytesIO()
            Image.new("RGB", (48,32), "orange").save(picture, "JPEG")
            picture.seek(0)
            data["photo"] = (picture, "test-device.jpg")
        with client.session_transaction() as saved:
            csrf = saved.get("csrf_token", "")
        return client.post(path, data={**data, "csrf_token": csrf}, **kwargs)

    def bootstrap(self):
        return self.post("/account/setup", {"name": "Alex Admin", "username": "admin",
                                          "email": "admin@example.test", "password": "correct-passphrase",
                                          "password_confirm": "correct-passphrase"})

    def create_member(self, username="tech", role="technician", password="member-passphrase"):
        return self.post("/accounts", {"name": "Member " + username, "username": username,
                                      "email": username + "@example.test", "role": role, "password": password})

    def login(self, username="admin", password="correct-passphrase", client=None, next_url=None):
        client = client or self.client
        client.get("/account/login")
        return self.post("/account/login", {"identifier": username, "password": password,
                                          "next": next_url or "/"}, client=client)

    def member(self, username="tech", role="technician"):
        self.create_member(username, role)
        client = self.app.test_client()
        self.assertEqual(self.login(username, "member-passphrase", client).status_code, 302)
        return client

    def user(self, username):
        with self.app.app_context():
            return dict(get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone())

    def edit(self, account_username, **changes):
        user = self.user(account_username)
        values = {"name": user["name"], "username": user["username"], "email": user["email"],
                  "role": user["role"], "active": str(user["active"]), **changes}
        return self.post(f"/accounts/{user['id']}/edit", values)

    def test_auth_required_production_and_staff_pages_protected(self):
        config = {**self.config, "TESTING": False}
        config.pop("AUTH_REQUIRED")
        app = create_app(config)
        self.assertTrue(app.config["AUTH_REQUIRED"])
        response = app.test_client().get("/repairs")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/account/setup", response.location)
        self.assertEqual(self.client.get("/camera/setup").status_code, 200)

    def test_first_administrator_is_local_only_without_trusting_host(self):
        response = self.client.get("/account/setup", headers={"Host": "localhost"}, environ_overrides={"REMOTE_ADDR": "192.168.1.5"})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b'name="password"', response.data)
        response = self.post("/account/setup", {"name": "Intruder", "username": "intruder",
                                                "password": "intruder-password", "password_confirm": "intruder-password"},
                             environ_overrides={"REMOTE_ADDR": "192.168.1.5"})
        self.assertEqual(response.status_code, 403)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 0)

    def test_setup_hashes_password_rotates_session_and_runs_once(self):
        with self.client.session_transaction() as saved:
            old_csrf = saved["csrf_token"]
            saved["stale"] = "discard"
        response = self.bootstrap()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/accounts"))
        user = self.user("admin")
        self.assertEqual(user["role"], "admin")
        self.assertTrue(user["password_hash"].startswith("scrypt:16384:8:1$"))
        self.assertTrue(check_password_hash(user["password_hash"], "correct-passphrase"))
        with self.client.session_transaction() as saved:
            self.assertNotEqual(saved["csrf_token"], old_csrf)
            self.assertNotIn("stale", saved)
            self.assertEqual(saved["user_id"], user["id"])
            self.assertNotIn("password", saved)
            self.assertNotIn("role", saved)
        self.post("/account/setup", {"name": "Another", "username": "another", "password": "another-password", "password_confirm": "another-password"})
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 1)

    def test_setup_validates_password_length_and_matching_confirmation(self):
        for password, confirm in [("tiny", "tiny"), ("long-enough-password", "different"), ("x" * 129, "x" * 129)]:
            response = self.post("/account/setup", {"name": "Admin", "username": "admin", "password": password, "password_confirm": confirm})
            self.assertEqual(response.status_code, 422)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 0)

    def test_login_by_username_or_email_and_generic_errors(self):
        self.bootstrap()
        self.post("/account/logout")
        self.assertEqual(self.login("ADMIN@EXAMPLE.TEST").status_code, 302)
        self.post("/account/logout")
        self.assertEqual(self.login("ADMIN").status_code, 302)
        self.post("/account/logout")
        for username in ["admin", "unknown"]:
            response = self.login(username, "incorrect-password")
            self.assertEqual(response.status_code, 401)
            self.assertIn("Identifiant ou mot de passe incorrect.".encode(), response.data)

    def test_login_rejects_external_or_script_redirects(self):
        self.bootstrap()
        for target in ["https://example.test", "//example.test", "/\\example.test", "javascript:alert(1)", "/account/logout"]:
            self.post("/account/logout")
            response = self.login(next_url=target)
            self.assertEqual(response.location, "/")
        self.post("/account/logout")
        self.assertEqual(self.login(next_url="/repairs?q=phone").location, "/repairs?q=phone")

    def test_login_rate_limit_is_persistent_and_expires(self):
        self.bootstrap()
        self.post("/account/logout")
        with patch("montek.auth.time.time", return_value=1000):
            for _ in range(8):
                self.assertEqual(self.login("admin", "wrong-password").status_code, 401)
            self.assertEqual(self.login().status_code, 429)
        with patch("montek.auth.time.time", return_value=1601):
            self.assertEqual(self.login().status_code, 302)

    def test_admin_creates_roles_duplicate_and_invalid_accounts_rejected(self):
        self.bootstrap()
        self.assertEqual(self.create_member().status_code, 302)
        self.assertEqual(self.create_member().status_code, 422)
        self.assertEqual(self.create_member("bad", "superadmin").status_code, 422)
        self.assertEqual(self.create_member("short", password="tiny").status_code, 422)
        self.assertEqual(self.create_member("manager", "manager").status_code, 302)
        self.assertEqual(self.create_member("desk", "front_desk").status_code, 302)
        self.assertEqual(self.create_member("second-admin", "admin").status_code, 302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 5)
        response = self.client.get("/accounts")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"scrypt:16384", response.data)

    def test_technician_permissions_are_enforced_on_server(self):
        self.bootstrap()
        tech = self.member()
        for path in ["/", "/repairs", "/tasks", "/clients", "/stock", "/account/password"]:
            self.assertEqual(tech.get(path).status_code, 200, path)
        for path in ["/accounts", "/settings", "/backup", "/reports", "/prices/scan", "/prices/catalog", "/prices/photos/999"]:
            self.assertEqual(tech.get(path).status_code, 403, path)
        self.assertEqual(self.post("/accounts", {"name": "Other", "username": "other", "role": "admin", "password": "other-password"}, tech).status_code, 403)
        self.assertEqual(self.post("/prices/catalog", {"name": "Cable", "price": "5"}, tech).status_code, 403)
        self.assertEqual(self.post("/clients", {"name": "Casey"}, tech).status_code, 403)

    def test_second_admin_can_operate_and_administer_accounts_or_database(self):
        self.bootstrap()
        manager = self.member("second-admin", "admin")
        for path in ["/reports", "/prices/catalog", "/stock", "/clients", "/accounts", "/settings", "/backup"]:
            self.assertEqual(manager.get(path).status_code, 200, path)
        with manager.session_transaction() as saved:
            account_id = saved["user_id"]
        with self.app.test_request_context("/"):
            from flask import session
            session["user_id"] = account_id
            session["auth_version"] = 1
            self.assertTrue(can("daily.manage"))
            self.assertTrue(can("database.manage"))

    def test_role_change_and_deactivation_revoke_existing_cookies(self):
        self.bootstrap()
        tech = self.member()
        self.assertEqual(self.edit("tech", role="admin").status_code, 302)
        response = tech.get("/repairs")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/account/login", response.location)
        self.assertEqual(self.login("tech", "member-passphrase", tech).status_code, 302)
        self.assertEqual(tech.get("/reports").status_code, 200)
        self.assertEqual(self.edit("tech", active="0").status_code, 302)
        self.assertEqual(tech.get("/repairs").status_code, 302)
        self.assertEqual(self.login("tech", "member-passphrase", tech).status_code, 401)

    def test_last_active_admin_cannot_be_removed_or_demoted(self):
        self.bootstrap()
        self.assertEqual(self.edit("admin", active="0").status_code, 422)
        self.assertEqual(self.edit("admin", role="technician").status_code, 422)
        self.assertEqual((self.user("admin")["role"], self.user("admin")["active"]), ("admin", 1))
        self.create_member("second-admin", "admin")
        self.assertEqual(self.edit("admin", role="technician").status_code, 422)
        self.assertEqual(self.edit("admin", username="renamed").status_code, 422)
        self.assertEqual(self.edit("second-admin", role="technician").status_code, 302)

    def test_reset_password_revokes_sessions_and_old_password(self):
        self.bootstrap()
        tech = self.member()
        self.assertEqual(self.edit("tech", password="new-member-passphrase").status_code, 302)
        self.assertEqual(tech.get("/tasks").status_code, 302)
        self.assertEqual(self.login("tech", "member-passphrase", tech).status_code, 401)
        self.assertEqual(self.login("tech", "new-member-passphrase", tech).status_code, 302)

    def test_own_password_change_requires_current_password_and_revokes_other_session(self):
        self.bootstrap()
        other = self.app.test_client()
        self.login(client=other)
        data = {"current_password": "wrong-password", "password": "new-admin-passphrase", "password_confirm": "new-admin-passphrase"}
        self.assertEqual(self.post("/account/password", data).status_code, 422)
        data["current_password"] = "correct-passphrase"
        self.assertEqual(self.post("/account/password", data).status_code, 302)
        self.assertEqual(self.client.get("/accounts").status_code, 200)
        self.assertEqual(other.get("/accounts").status_code, 302)
        self.assertTrue(check_password_hash(self.user("admin")["password_hash"], "new-admin-passphrase"))

    def test_logout_is_post_only_and_csrf_protected(self):
        self.bootstrap()
        self.assertEqual(self.client.get("/account/logout").status_code, 405)
        self.assertEqual(self.client.post("/account/logout", data={"csrf_token": "wrong"}).status_code, 400)
        self.assertEqual(self.client.get("/accounts").status_code, 200)
        response = self.post("/account/logout")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/accounts").status_code, 302)
        with self.client.session_transaction() as saved:
            self.assertNotIn("user_id", saved)

    def test_camera_session_state_requires_a_fresh_account_not_the_legacy_pin(self):
        self.app.config["LAN_PIN"] = "12468"
        state = self.client.get("/session-state")
        self.assertEqual(state.json, {"staff": False, "target": "/account/setup"})
        self.bootstrap()
        tech = self.member()
        self.assertEqual(tech.get("/session-state").json, {"staff": True})
        self.edit("tech", active="0")
        self.assertEqual(tech.get("/session-state").json, {"staff": False, "target": "/account/login"})

    def test_kiosk_isolated_and_return_code_cannot_restore_a_revoked_account(self):
        self.app.config["LAN_PIN"] = "12468"
        self.bootstrap()
        tech = self.member("second-admin", "admin")
        self.assertEqual(tech.get("/intakes").status_code, 200)
        self.assertEqual(self.post("/intake/start", {"kind": "intake"}, tech).status_code, 302)
        self.assertEqual(tech.get("/intake").status_code, 200)
        self.assertEqual(tech.get("/session-state").json, {"staff": False, "target": "/intake"})
        for path in ["/accounts", "/settings", "/account/login", "/prices/catalog", "/repairs"]:
            response = tech.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response.location.endswith("/intake"), path)
        self.assertEqual(self.post("/intake/exit", {"return_code": "12468"}, tech).status_code, 422)
        self.edit("second-admin", active="0")
        response = self.post("/intake/exit", {"return_code": "9030"}, tech)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(tech.get(response.location).status_code, 302)
        self.assertEqual(tech.get("/session-state").json, {"staff": False, "target": "/account/login"})

    def test_private_images_and_scan_results_require_account_or_scoped_kiosk_session(self):
        self.bootstrap()
        anonymous = self.app.test_client()
        for path in ["/photos/" + "a" * 32 + ".jpg", "/prices/photos/1", "/qr/image", "/repairs/1/summary"]:
            response = anonymous.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/account/login", response.location, path)
        tech = self.member()
        for path in ["/photos/" + "a" * 32 + ".jpg", "/repairs/999/summary"]:
            self.assertEqual(tech.get(path).status_code, 404, path)
        self.assertEqual(tech.get("/prices/photos/999").status_code, 403)

    def test_disabled_auth_keeps_legacy_workshop_permissions(self):
        app = create_app({**self.config, "AUTH_REQUIRED": False})
        with app.test_request_context("/"):
            self.assertIsNone(current_user())
            self.assertTrue(can("settings"))


if __name__ == "__main__":
    unittest.main()
