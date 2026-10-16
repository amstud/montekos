import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID
from local_https import ensure_certificate, setup_application, SetupServer
from lan_address import choose_port, local_url, announce_local_name
import run
import test_app


class LocalHttpsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name) / "tls"

    def tearDown(self):
        self.temp.cleanup()

    def certificate(self, hosts=None):
        return ensure_certificate(self.folder, hosts or ["montek.local", "montek.os", "192.168.1.10"])

    def test_certificate_chain_names_usage_and_public_download(self):
        tls = self.certificate()
        ca = x509.load_der_x509_certificate(tls["public_certificate"])
        cert = x509.load_pem_x509_certificate((self.folder / "server.pem").read_bytes())
        cert.verify_directly_issued_by(ca)
        self.assertTrue(ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertFalse(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertIn(ExtendedKeyUsageOID.SERVER_AUTH, cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertIn("montek.local", names.get_values_for_type(x509.DNSName))
        self.assertIn("montek.os", names.get_values_for_type(x509.DNSName))
        self.assertEqual(str(names.get_values_for_type(x509.IPAddress)[1]), "192.168.1.10")
        self.assertNotIn(b"PRIVATE KEY", tls["public_certificate"])
        self.assertEqual(len(tls["fingerprint"].split(":")), 32)

    def test_repeat_start_keeps_trusted_ca_and_server_certificate(self):
        first = self.certificate()
        original = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        second = self.certificate()
        self.assertEqual(first["public_certificate"], second["public_certificate"])
        self.assertEqual(original, {path.name: path.read_bytes() for path in self.folder.iterdir()})

    def test_changed_ip_renews_leaf_without_changing_phone_trust(self):
        first = self.certificate()
        original = (self.folder / "server.pem").read_bytes()
        second = self.certificate(["montek.local", "montek.os", "192.168.1.20"])
        self.assertEqual(first["public_certificate"], second["public_certificate"])
        self.assertNotEqual(original, (self.folder / "server.pem").read_bytes())
        leaf = x509.load_pem_x509_certificate((self.folder / "server.pem").read_bytes())
        self.assertIn("192.168.1.20", [str(ip) for ip in leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)])

    def test_incomplete_or_corrupt_ca_is_not_silently_replaced(self):
        self.certificate()
        path = self.folder / "montek-ca.pem"
        original = path.read_bytes()
        path.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.certificate()
        self.assertEqual(path.read_bytes(), b"corrupt")
        path.write_bytes(original)
        (self.folder / "montek-ca.key").unlink()
        with self.assertRaisesRegex(ValueError, "incomplet"):
            self.certificate()
        self.assertEqual(path.read_bytes(), original)

    def test_bootstrap_only_serves_setup_and_public_certificate(self):
        tls = self.certificate()
        app = setup_application({"CAMERA_PUBLIC_CERT": tls["public_certificate"],
            "CAMERA_CERT_NAME": tls["name"], "CAMERA_CERT_FINGERPRINT": tls["fingerprint"],
            "CAMERA_HTTPS_URL": "https://montek.local"})
        client = app.test_client()
        html = client.get("/").get_data(as_text=True)
        self.assertIn("https://montek.local", html)
        self.assertIn(tls["name"], html)
        self.assertIn(tls["fingerprint"], html)
        cert = client.get("/camera/certificate")
        self.assertEqual(cert.data, tls["public_certificate"])
        self.assertIn("Montek-OS-local.cer", cert.headers["Content-Disposition"])
        self.assertIn("no-store", cert.headers["Cache-Control"])
        for path in ("/repairs", "/login", "/camera/server.key", "/instance/tls/montek-ca.key", "/tasks"):
            self.assertEqual(client.get(path).status_code, 404)
        self.assertEqual(client.post("/camera/certificate").status_code, 405)

    def test_application_setup_before_pin_has_no_dossiers_or_private_keys(self):
        case = test_app.MontekTests()
        case.setUp()
        try:
            case.app.config.update(LAN_PIN="12468", SESSION_COOKIE_SECURE=True)
            client = case.app.test_client()
            response = client.get("/camera/setup", base_url="https://montek.local")
            self.assertEqual(response.status_code, 200)
            self.assertIn("lancer.bat", response.get_data(as_text=True))
            self.assertIn("choix 1", response.get_data(as_text=True))
            self.assertNotIn("Dell XPS", response.get_data(as_text=True))
            self.assertIn("Secure", response.headers["Set-Cookie"])
            self.assertEqual(client.get("/camera/certificate").status_code, 404)
            self.assertEqual(client.get("/repairs").status_code, 302)
        finally:
            case.tearDown()

    def test_https_ports_and_mdns_use_https_service_type(self):
        self.assertEqual(local_url("montek.local", 443, "https"), "https://montek.local")
        self.assertEqual(local_url("montek.local", 5443, "https"), "https://montek.local:5443")
        with patch("lan_address.port_available", side_effect=[False, True]):
            self.assertEqual(choose_port(True, secure=True), 5443)
        fake = types.SimpleNamespace(IPVersion=types.SimpleNamespace(V4Only=4), ServiceInfo=MagicMock(), Zeroconf=MagicMock())
        with patch.dict("sys.modules", {"zeroconf": fake}):
            announcement, error = announce_local_name([{"address": "192.168.1.10", "gateway": "192.168.1.1"}], 443, "https")
            self.assertIsNone(error)
            self.assertEqual(fake.ServiceInfo.call_args.args[:2], ("_https._tcp.local.", "Montek OS._https._tcp.local."))
            announcement.close()

    def test_https_launch_passes_tls_and_closes_both_publishers_on_failure(self):
        tls = {"context": object(), "public_certificate": b"public", "fingerprint": "AB:CD", "name": "Montek test"}
        server, announcement, app = MagicMock(), MagicMock(), MagicMock()
        server.port = 80
        app.run.side_effect = RuntimeError("fake server failure")
        with patch("run.choose_port", return_value=443), patch("run.network_interfaces", return_value=[{"address":"192.168.1.10"}]), \
             patch("local_https.ensure_certificate", return_value=tls), patch("local_https.SetupServer", return_value=server), \
             patch("run.announce_local_name", return_value=(announcement, None)), patch("run.create_app", return_value=app) as create, \
             patch("builtins.print"):
            with self.assertRaises(RuntimeError):
                run.main(["--lan", "--https"])
            config = create.call_args.args[0]
            self.assertTrue(config["SESSION_COOKIE_SECURE"])
            self.assertEqual(config["LAN_PIN"], "12468")
            self.assertEqual(config["CAMERA_HTTPS_URL"], "https://montek.local")
            self.assertEqual(config["CAMERA_SETUP_URL"], "http://montek.local")
            self.assertIs(app.run.call_args.kwargs["ssl_context"], tls["context"])
            announcement.close.assert_called_once()
            server.close.assert_called_once()

    def test_setup_listener_falls_back_and_closes_once(self):
        fake = MagicMock()
        fake.server_port = 5080
        with patch("local_https.make_server", side_effect=[OSError("busy"), fake]), patch("local_https.threading.Thread"):
            listener = SetupServer({})
            self.assertEqual(listener.port, 5080)
            listener.close()
            listener.close()
            fake.shutdown.assert_called_once()
            fake.server_close.assert_called_once()

    def test_bootstrap_failure_closes_mdns_and_does_not_start_app(self):
        tls = {"context": object(), "public_certificate": b"public", "fingerprint": "AB:CD", "name": "Montek test"}
        announcement = MagicMock()
        with patch("run.choose_port", return_value=443), patch("run.network_interfaces", return_value=[]), \
             patch("local_https.ensure_certificate", return_value=tls), patch("local_https.SetupServer", side_effect=ValueError("busy")), \
             patch("run.announce_local_name", return_value=(announcement, None)), patch("run.create_app") as create:
            with self.assertRaises(ValueError):
                run.main(["--lan", "--https"])
            announcement.close.assert_called_once()
            create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
