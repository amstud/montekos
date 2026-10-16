import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from werkzeug.test import Client
from werkzeug.wrappers import Response

import launcher
import private_https as private
import run


HOST = "montek.atelier-test.ts.net"
NODE = {"BackendState": "Running", "Self": {"DNSName": HOST + ".", "Online": True},
        "CertDomains": [HOST], "Peer": {"private-person": {"token": "not-for-the-ui"}}}
READY = {"TCP": {"443": {"HTTPS": True}},
         "Web": {HOST + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:5000"}}}}}
CONNECTION = {"executable": "C:/Program Files/Tailscale/tailscale.exe", "hostname": HOST,
              "port": 5000, "url": "https://" + HOST}


class PrivateHttpsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.profile = Path(self.temp.name) / "private_https.json"
        self.profile_patch = patch.object(private, "CONFIG_PATH", self.profile)
        self.profile_patch.start()

    def tearDown(self):
        self.profile_patch.stop()
        self.temp.cleanup()

    def test_hostname_is_exact_tailscale_dns_name_only(self):
        self.assertEqual(private.valid_hostname(HOST.upper() + "."), HOST)
        for host in ("montek.os", "https://" + HOST, HOST + "/", "ts.net", "evil.ts.net",
                     "montek.tail.ts.net.evil", "-montek.tail.ts.net", "a." + "b" * 64 + ".ts.net"):
            with self.subTest(host=host), self.assertRaises(private.PrivateHTTPSError):
                private.valid_hostname(host)

    def test_missing_installation_is_read_only_and_has_official_link(self):
        with patch.object(private, "tailscale_path", return_value=None), patch.object(private.subprocess, "run") as command:
            info = private.status_info()
            self.assertFalse(info["installed"])
            self.assertEqual(info["download_url"], "https://tailscale.com/download")
            with self.assertRaisesRegex(private.PrivateHTTPSError, "Installez Tailscale"):
                private.prepare_connection()
        command.assert_not_called()
        self.assertFalse(self.profile.exists())

    def test_logged_out_and_offline_do_not_announce_a_link(self):
        for node in ({"BackendState": "NeedsLogin", "Self": {}}, {**NODE, "Self": {"DNSName": HOST, "Online": False}}):
            with self.subTest(node=node), patch.object(private, "tailscale_path", return_value="tailscale"), \
                    patch.object(private, "_json_command", return_value=node) as read:
                info = private.status_info()
                self.assertTrue(info["installed"])
                self.assertFalse(info["connected"])
                self.assertEqual(info["url"], "")
                self.assertIn("Connectez", info["message"])
                self.assertEqual(read.call_count, 1)

    def test_disabled_https_requires_user_consent_and_never_enables_it(self):
        node = {**NODE, "CertDomains": []}
        with patch.object(private, "tailscale_path", return_value="tailscale"), \
                patch.object(private, "_json_command", side_effect=[node, {}, node]), \
                patch.object(private.subprocess, "run") as command:
            info = private.status_info()
            self.assertTrue(info["connected"])
            self.assertFalse(info["https_enabled"])
            self.assertIn("Activez HTTPS", info["message"])
            with self.assertRaisesRegex(private.PrivateHTTPSError, "registre des certificats"):
                private.prepare_connection()
        command.assert_not_called()

    def test_ready_info_contains_no_peer_details_or_cli_tokens(self):
        with patch.object(private, "tailscale_path", return_value="tailscale"), \
                patch.object(private, "_json_command", side_effect=[NODE, READY]) as read:
            info = private.status_info()
        self.assertTrue(info["serve_ready"])
        self.assertTrue(info["https_enabled"])
        self.assertFalse(info["conflict"])
        self.assertEqual(info["url"], "https://" + HOST)
        self.assertNotIn("not-for-the-ui", json.dumps(info))
        self.assertEqual([call.args[1] for call in read.call_args_list],
                         [["status", "--json"], ["serve", "status", "--json"]])

    def test_read_only_json_commands_have_timeout_no_shell_and_reject_bad_json(self):
        result = SimpleNamespace(returncode=0, stdout="[]")
        with patch.object(private.subprocess, "run", return_value=result) as command:
            with self.assertRaises(private.PrivateHTTPSError):
                private._json_command("tailscale", ["status", "--json"])
        self.assertFalse(command.call_args.kwargs["shell"])
        self.assertEqual(command.call_args.kwargs["timeout"], 5)
        for failure in (subprocess.TimeoutExpired("tailscale", 5), OSError("unavailable")):
            with self.subTest(failure=failure), patch.object(private.subprocess, "run", side_effect=failure):
                with self.assertRaisesRegex(private.PrivateHTTPSError, "ne répond pas"):
                    private._json_command("tailscale", ["status", "--json"])

    def test_conflicting_services_funnel_and_unknown_configuration_are_not_overwritten(self):
        variants = [
            {"TCP": {"443": {"TCPForward": "127.0.0.1:8000"}}},
            {**READY, "Web": {HOST + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}}},
            {**READY, "AllowFunnel": {HOST + ":443": True}},
            {"Foreground": {"session": READY}},
            {"Foreground": {"session": {"AllowFunnel": {HOST + ":443": True}}}},
            {"Foreground": {"session": {"Web": 1}}},
            {"UnrecognizedSchema": READY},
            {"Web": []},
            {**READY, "Web": {HOST + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:5000"},
                                                                    "/other": {"Text": "other service"}}}}},
        ]
        for configuration in variants:
            with self.subTest(configuration=configuration), \
                    patch.object(private, "_json_command", side_effect=[NODE, configuration]), \
                    patch.object(private.subprocess, "run") as mutate:
                with self.assertRaises(private.PrivateHTTPSError):
                    private.enable_connection(CONNECTION)
                mutate.assert_not_called()
                self.assertFalse(self.profile.exists())

    def test_unrelated_ports_and_services_are_preserved(self):
        other = {"TCP": {"8443": {"HTTPS": True}},
                 "Web": {HOST + ":8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}},
                 "Services": {"svc:other": {"TCP": {"443": {"HTTPS": True}}}}}
        self.assertEqual(private._serve_state(other, HOST, 5000), "empty")
        self.assertIn("8443", other["TCP"])

    def test_enable_uses_only_private_local_upstream_and_saves_after_verification(self):
        with patch.object(private, "_json_command", side_effect=[NODE, {}, READY]), \
                patch.object(private.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as mutate:
            self.assertEqual(private.enable_connection(CONNECTION), "https://" + HOST)
        self.assertEqual(mutate.call_args.args[0], [CONNECTION["executable"], "serve", "--bg", "--https=443",
                                                   "http://127.0.0.1:5000"])
        self.assertFalse(mutate.call_args.kwargs["shell"])
        self.assertEqual(mutate.call_args.kwargs["timeout"], 30)
        self.assertEqual(private.load_configuration(), {"enabled": True, "hostname": HOST, "port": 5000})
        self.assertTrue(private.configured())

    def test_matching_configuration_is_reused_without_mutating_serve(self):
        with patch.object(private, "_json_command", side_effect=[NODE, READY, READY]), \
                patch.object(private.subprocess, "run") as mutate:
            private.enable_connection(CONNECTION)
        mutate.assert_not_called()
        self.assertTrue(self.profile.exists())

    def test_changed_account_or_hostname_is_rejected_before_serve_mutation(self):
        node = {**NODE, "Self": {"DNSName": "other.atelier-test.ts.net"}, "CertDomains": ["other.atelier-test.ts.net"]}
        with patch.object(private, "_json_command", return_value=node), patch.object(private.subprocess, "run") as mutate:
            with self.assertRaisesRegex(private.PrivateHTTPSError, "a changé"):
                private.enable_connection(CONNECTION)
        mutate.assert_not_called()

    def test_unconfirmed_or_failed_serve_does_not_save_profile(self):
        with patch.object(private, "_json_command", side_effect=[NODE, {}, {}]), \
                patch.object(private.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
            with self.assertRaisesRegex(private.PrivateHTTPSError, "pas été confirmé"):
                private.enable_connection(CONNECTION)
        self.assertFalse(self.profile.exists())
        for failure in (SimpleNamespace(returncode=1), subprocess.TimeoutExpired("tailscale", 30)):
            arguments = {"side_effect": failure} if isinstance(failure, Exception) else {"return_value": failure}
            with self.subTest(failure=failure), patch.object(private, "_json_command", side_effect=[NODE, {}]), \
                    patch.object(private.subprocess, "run", **arguments):
                with self.assertRaises(private.PrivateHTTPSError):
                    private.enable_connection(CONNECTION)
                self.assertFalse(self.profile.exists())

    def test_profile_validation_rejects_partial_invalid_or_arbitrary_addresses(self):
        for data in ([], {"enabled": True}, {"enabled": True, "hostname": "evil.example", "port": 5000},
                     {"enabled": True, "hostname": HOST, "port": True},
                     {"enabled": True, "hostname": HOST, "port": 80}):
            self.profile.write_text(json.dumps(data), encoding="utf-8")
            self.assertIsNone(private.load_configuration())
        self.profile.write_text("{broken", encoding="utf-8")
        self.assertFalse(private.configured())

    def test_private_proxy_trusts_exact_host_on_loopback_and_no_forwarded_headers(self):
        def application(environ, start_response):
            response = Response(json.dumps({"scheme": environ["wsgi.url_scheme"],
                "host": environ["SERVER_NAME"], "proxy": environ.get("montek.private_proxy"),
                "remote": environ["REMOTE_ADDR"]}), content_type="application/json")
            return response(environ, start_response)
        client = Client(private.PrivateHTTPSProxy(application, HOST), Response)
        for host in (HOST, HOST + ":443"):
            response = client.get("/", base_url="http://" + host,
                environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-Proto": "http", "X-Forwarded-Host": "evil.example",
                         "X-Forwarded-For": "8.8.8.8"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(json.loads(response.data), {"scheme": "https", "host": HOST,
                                                         "proxy": True, "remote": "127.0.0.1"})
        for host, remote in ((HOST, "192.168.1.2"), ("127.0.0.1:5000", "127.0.0.1"),
                             (HOST + ".evil", "127.0.0.1"), (HOST + ":5000", "127.0.0.1")):
            response = client.get("/", base_url="http://" + host,
                environ_overrides={"REMOTE_ADDR": remote}, headers={"X-Forwarded-Host": HOST})
            self.assertEqual(response.status_code, 400)
        public_request = client.get("/", base_url="http://" + HOST,
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"}, headers={"Tailscale-Funnel-Request": "?1"})
        self.assertEqual(public_request.status_code, 400)

    def test_run_binds_backend_before_enable_and_closes_it(self):
        app, listener = MagicMock(), MagicMock()
        actions = []
        with patch.object(private, "prepare_connection", return_value=CONNECTION), \
                patch.object(run, "create_app", return_value=app) as create, \
                patch("werkzeug.serving.make_server", side_effect=lambda *args, **kwargs: actions.append("bind") or listener) as bind, \
                patch.object(private, "enable_connection", side_effect=lambda value: actions.append("enable") or value["url"]), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(run.main(["--tailscale"]), 0)
        self.assertEqual(actions, ["bind", "enable"])
        self.assertEqual(bind.call_args.args[:2], ("127.0.0.1", 5000))
        self.assertTrue(bind.call_args.kwargs["threaded"])
        config = create.call_args.args[0]
        self.assertTrue(config["SESSION_COOKIE_SECURE"])
        self.assertTrue(config["PRIVATE_HTTPS"])
        self.assertEqual(config["EXTERNAL_HTTPS_URL"], "https://" + HOST)
        self.assertIsNone(config["LAN_PIN"])
        app.run.assert_not_called()
        listener.serve_forever.assert_called_once()
        listener.server_close.assert_called_once()

    def test_occupied_backend_never_configures_serve_or_falls_back_to_lan(self):
        with patch.object(private, "prepare_connection", return_value=CONNECTION), \
                patch.object(run, "create_app", return_value=MagicMock()), \
                patch("werkzeug.serving.make_server", side_effect=SystemExit(1)), \
                patch.object(private, "enable_connection") as enable:
            with self.assertRaisesRegex(private.PrivateHTTPSError, "occupé"):
                run.main(["--tailscale"])
        enable.assert_not_called()

    def test_failed_serve_closes_owned_backend_and_never_serves_http(self):
        listener = MagicMock()
        with patch.object(private, "prepare_connection", return_value=CONNECTION), \
                patch.object(run, "create_app", return_value=MagicMock()), \
                patch("werkzeug.serving.make_server", return_value=listener), \
                patch.object(private, "enable_connection", side_effect=private.PrivateHTTPSError("refused")):
            with self.assertRaises(private.PrivateHTTPSError):
                run.main(["--tailscale"])
        listener.serve_forever.assert_not_called()
        listener.server_close.assert_called_once()

    def test_private_launcher_fresh_and_configured_defaults_preserve_old_shortcuts(self):
        for selection, configured, expected in (("5", False, ["--tailscale"]),
                                               ("", False, ["--tailscale"]),
                                               ("", True, ["--tailscale"]),
                                               ("1", True, ["--lan", "--https"]),
                                               ("2", True, []), ("3", True, ["--lan"])):
            if configured:
                self.profile.write_text(json.dumps({"enabled": True, "hostname": HOST, "port": 5000}), encoding="utf-8")
            else:
                self.profile.unlink(missing_ok=True)
            with self.subTest(selection=selection, configured=configured), \
                    patch("builtins.input", return_value=selection), \
                    patch.object(launcher.run, "main", return_value=0) as launch, redirect_stdout(io.StringIO()):
                self.assertEqual(launcher.main([]), 0)
                launch.assert_called_once_with(expected)


if __name__ == "__main__":
    unittest.main()
