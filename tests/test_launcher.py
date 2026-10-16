import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch
import lan_address
import run

INTERFACES = [{"name": "Wi-Fi", "address": "192.168.1.5", "gateway": "192.168.1.1", "mac": "11-22-33-44-55-66", "metric": 10}]


class LauncherTests(unittest.TestCase):
    def test_private_network_addresses_exclude_loopback_public_link_local_and_cgnat(self):
        for address in ("192.168.1.2", "10.1.2.3", "172.16.0.1", "172.31.255.254"):
            self.assertTrue(lan_address.private_ipv4(address), address)
        for address in ("127.0.0.1", "169.254.1.2", "8.8.8.8", "100.64.1.2", "172.32.0.1", "::1", "bad"):
            self.assertFalse(lan_address.private_ipv4(address), address)

    def test_lan_uses_port80_fixed_requested_pin_and_closes_announcement(self):
        app, announcement = Mock(), Mock()
        with patch("run.choose_port", return_value=80), patch("run.network_interfaces", return_value=INTERFACES), patch("run.announce_local_name", return_value=(announcement, None)), patch("run.print_network_details"), patch("run.create_app", return_value=app) as create, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(run.main(["--lan"]), 0)
        create.assert_called_once_with({"LAN_PIN": "12468"})
        app.run.assert_called_once_with(host="0.0.0.0", port=80, debug=False)
        self.assertIn("http://montek.local", output.getvalue())
        announcement.close.assert_called_once_with()

    def test_default_lan_port_falls_back_only_if_80_is_occupied(self):
        with patch("lan_address.port_available", side_effect=[False, True]) as available:
            self.assertEqual(lan_address.choose_port(lan=True), 5000)
        self.assertEqual(available.call_args_list[0].args, ("0.0.0.0", 80))
        self.assertEqual(available.call_args_list[1].args, ("0.0.0.0", 5000))
        with patch("lan_address.port_available", return_value=False):
            with self.assertRaises(ValueError):
                lan_address.choose_port(lan=True, requested=80)

    def test_explicit_port_is_not_replaced_and_invalid_ports_are_rejected(self):
        with patch("lan_address.port_available", return_value=True):
            self.assertEqual(lan_address.choose_port(lan=True, requested=8080), 8080)
        for value in (0, -1, 65536):
            with self.assertRaises(ValueError):
                lan_address.choose_port(lan=True, requested=value)

    def test_default_local_launch_remains_loopback5000_without_mdns(self):
        app = Mock()
        with patch("run.choose_port", return_value=5000), patch("run.announce_local_name") as announce, patch("run.create_app", return_value=app) as create, redirect_stdout(io.StringIO()):
            run.main([])
        create.assert_called_once_with({"LAN_PIN": None})
        app.run.assert_called_once_with(host="127.0.0.1", port=5000, debug=False)
        announce.assert_not_called()

    def test_fallback_port_and_failed_announcement_are_visible(self):
        app = Mock()
        with patch("run.choose_port", return_value=5000), patch("run.network_interfaces", return_value=INTERFACES), patch("run.announce_local_name", return_value=(None, "Nom indisponible")), patch("run.print_network_details"), patch("run.create_app", return_value=app) as create, redirect_stdout(io.StringIO()) as output:
            run.main(["--lan"])
        self.assertIn("http://127.0.0.1:5000", output.getvalue())
        self.assertIn("admin / 3416", output.getvalue())
        self.assertNotIn("Code d'accès atelier", output.getvalue())
        self.assertIn("port 80 est occupé", output.getvalue())
        self.assertIn("Nom indisponible", output.getvalue())
        self.assertNotIn("nom annoncé", output.getvalue())
        create.assert_called_once_with({"LAN_PIN": "12468"})

    def test_announcement_closes_even_if_server_or_application_creation_fails(self):
        for fail_creation in (False, True):
            app, announcement = Mock(), Mock()
            app.run.side_effect = RuntimeError("Server stopped")
            create = Mock(side_effect=RuntimeError("Init failed")) if fail_creation else Mock(return_value=app)
            with patch("run.choose_port", return_value=80), patch("run.network_interfaces", return_value=INTERFACES), patch("run.announce_local_name", return_value=(announcement, None)), patch("run.print_network_details"), patch("run.create_app", create), redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    run.main(["--lan"])
            announcement.close.assert_called_once_with()

    def test_network_diagnostic_does_not_create_app_or_start_publisher(self):
        with patch("run.print_network_details") as details, patch("run.create_app") as create, patch("run.announce_local_name") as announce, patch.dict("run.os.environ", {"MONTEK_HOST": "montek.os"}):
            self.assertEqual(run.main(["--network-info"]), 0)
        details.assert_called_once_with("montek.os", 80, detailed=True)
        create.assert_not_called()
        announce.assert_not_called()

    def test_name_validation_and_port_formatting(self):
        self.assertEqual(lan_address.local_name("Montek.OS."), "montek.os")
        for name in ("localhost", "https://montek.os", "montek.os/path", "bad name.os", "-bad.os", "bad..os"):
            with self.assertRaises(ValueError):
                lan_address.local_name(name)
        self.assertEqual(lan_address.local_url("montek.local", 80), "http://montek.local")
        self.assertEqual(lan_address.local_url("montek.local", 5000), "http://montek.local:5000")

    def test_windows_physical_network_data_sorted_and_sanitized(self):
        data = [
            {"name": "Ethernet", "address": "192.168.2.10", "gateway": "192.168.2.1", "mac": "AA-BB-CC-DD-EE-FF", "metric": 40},
            {"name": "Wi-Fi", "address": "192.168.1.10", "gateway": "192.168.1.1", "mac": "11-22-33-44-55-66", "metric": 20},
            {"name": "Bad", "address": "8.8.8.8", "gateway": "192.168.1.1", "metric": 10},
            {"name": "Duplicate", "address": "192.168.1.10", "gateway": "192.168.1.1"},
        ]
        with patch("lan_address.os.name", "nt"), patch("lan_address.subprocess.run", return_value=SimpleNamespace(stdout=json.dumps(data))) as command:
            items = lan_address.network_interfaces()
        self.assertEqual([item["name"] for item in items], ["Wi-Fi", "Ethernet"])
        self.assertIn("-Physical", command.call_args.args[0][-1])
        self.assertFalse(command.call_args.kwargs.get("shell", False))

    def test_network_fallback_requires_manual_verification_and_is_not_announced(self):
        with patch("lan_address.os.name", "nt"), patch("lan_address.subprocess.run", side_effect=OSError()), patch("lan_address.socket.gethostbyname_ex", return_value=("PC", [], ["127.0.0.1", "192.168.1.5", "169.254.3.1"])):
            items = lan_address.network_interfaces()
        self.assertEqual([item["address"] for item in items], ["192.168.1.5"])
        self.assertEqual(items[0]["name"], "Adresse à vérifier")
        announcement, error = lan_address.announce_local_name(items, 80)
        self.assertIsNone(announcement)
        self.assertIn("physique non détectée", error)

    def test_mdns_publishes_current_ipv4_port_and_stable_hostname_without_pin(self):
        for port, ip in ((80, "192.168.1.5"), (5000, "192.168.1.25")):
            publisher, service = Mock(), object()
            api = SimpleNamespace(IPVersion=SimpleNamespace(V4Only=4), Zeroconf=Mock(return_value=publisher), ServiceInfo=Mock(return_value=service))
            with patch.dict(sys.modules, {"zeroconf": api}):
                announcement, error = lan_address.announce_local_name([{**INTERFACES[0], "address": ip}], port)
            self.assertIsNone(error)
            publisher.register_service.assert_called_once_with(service, allow_name_change=False)
            self.assertEqual(api.ServiceInfo.call_args.kwargs["server"], "montek.local.")
            self.assertEqual(api.ServiceInfo.call_args.kwargs["port"], port)
            self.assertEqual(api.ServiceInfo.call_args.kwargs["properties"], {"path": "/"})
            self.assertEqual(api.ServiceInfo.call_args.kwargs["addresses"], [lan_address.socket.inet_aton(ip)])
            announcement.close()
            publisher.unregister_service.assert_called_once_with(service)
            publisher.close.assert_called_once_with()

    def test_mdns_name_conflict_or_network_failure_closes_publisher_and_returns_fallback(self):
        publisher = Mock()
        publisher.register_service.side_effect = RuntimeError("Conflict")
        api = SimpleNamespace(IPVersion=SimpleNamespace(V4Only=4), Zeroconf=Mock(return_value=publisher), ServiceInfo=Mock())
        with patch.dict(sys.modules, {"zeroconf": api}):
            announcement, error = lan_address.announce_local_name(INTERFACES, 80)
        self.assertIsNone(announcement)
        self.assertIn("utilisez l'adresse directe", error)
        publisher.close.assert_called_once_with()

    def test_missing_mdns_dependency_returns_actionable_fallback(self):
        with patch.dict(sys.modules, {"zeroconf": None}):
            announcement, error = lan_address.announce_local_name(INTERFACES, 80)
        self.assertIsNone(announcement)
        self.assertIn("installer.bat", error)

    def test_shutdown_closes_once_even_after_lost_wifi(self):
        publisher, service = Mock(), object()
        publisher.unregister_service.side_effect = OSError("Wi-Fi down")
        announcement = lan_address.LocalAnnouncement(publisher, service)
        announcement.close()
        announcement.close()
        publisher.close.assert_called_once_with()

    def test_network_instructions_explain_router_setup_not_a_live_os_alias(self):
        with redirect_stdout(io.StringIO()) as output:
            lan_address.print_network_details("montek.os", 80, detailed=True, interfaces=INTERFACES)
        text = output.getvalue()
        for value in ("DNS local du routeur à configurer", "http://montek.os", "montek.os -> 192.168.1.5", "11-22-33-44-55-66", "Réservez", "ne modifie ni Windows ni le routeur"):
            self.assertIn(value, text)


if __name__ == "__main__":
    unittest.main()
