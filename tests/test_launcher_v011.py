import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

import launcher


class UnifiedLauncherTests(unittest.TestCase):
    def test_enter_starts_private_phone_mode_and_explains_setup(self):
        with patch("builtins.input", return_value=""), patch("launcher.run.main", return_value=0) as start, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(launcher.main([]), 0)
        start.assert_called_once_with(["--tailscale"])
        self.assertIn("compte atelier", output.getvalue())
        self.assertNotIn("PIN atelier", output.getvalue())
        self.assertIn("certificat HTTPS est géré automatiquement", output.getvalue())
        self.assertIn("Ctrl+C", output.getvalue())

    def test_pc_only_and_network_http_are_explicit_choices(self):
        for choice, expected in (("2", []), ("3", ["--lan"])):
            with self.subTest(choice=choice), patch("builtins.input", return_value=choice), patch("launcher.run.main", return_value=0) as start, redirect_stdout(io.StringIO()):
                self.assertEqual(launcher.main([]), 0)
                start.assert_called_once_with(expected)

    def test_network_info_returns_to_menu_without_starting_default_mode(self):
        with patch("builtins.input", side_effect=["4", "0"]), patch("launcher.run.main", return_value=0) as start, redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.main([]), 0)
        start.assert_called_once_with(["--network-info"])

    def test_network_info_then_default_starts_https(self):
        with patch("builtins.input", side_effect=["4", ""]), patch("launcher.run.main", return_value=0) as start, redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.main([]), 0)
        self.assertEqual(start.call_args_list, [call(["--network-info"]), call(["--tailscale"])])

    def test_unknown_choice_reprompts_and_quit_never_starts_server(self):
        with patch("builtins.input", side_effect=["wrong", "0"]), patch("launcher.run.main") as start, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(launcher.main([]), 0)
        start.assert_not_called()
        self.assertIn("Choisissez", output.getvalue())

    def test_command_line_options_are_forwarded_without_menu(self):
        args = ["--lan", "--https", "--port", "5443"]
        with patch("builtins.input") as prompt, patch("launcher.run.main", return_value=0) as start:
            self.assertEqual(launcher.main(args), 0)
        prompt.assert_not_called()
        start.assert_called_once_with(args)

    def test_ctrl_c_stops_cleanly_in_menu_or_server(self):
        with patch("builtins.input", side_effect=KeyboardInterrupt), patch("launcher.run.main") as start, redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.main([]), 0)
        start.assert_not_called()
        with patch("launcher.run.main", side_effect=KeyboardInterrupt), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(launcher.main(["--lan", "--https"]), 0)
        self.assertIn("arrêté", output.getvalue())

    def test_secure_failure_is_visible_and_does_not_fall_back_to_http(self):
        with patch("builtins.input", return_value="1"), patch("launcher.run.main", side_effect=ValueError("Port 443 occupé")) as start, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as error:
            self.assertEqual(launcher.main([]), 1)
        start.assert_called_once_with(["--lan", "--https"])
        self.assertIn("Port 443 occupé", error.getvalue())

    def test_distribution_has_two_self_contained_batch_files(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual({path.name for path in root.glob("*.bat")}, {"installer.bat", "lancer.bat"})
        installer = (root / "installer.bat").read_text(encoding="utf-8")
        self.assertNotIn("detecter_python.bat", installer)
        self.assertIn(':probe', installer)
        self.assertIn('py -3', installer)
        self.assertIn('launcher.py %*', (root / "lancer.bat").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
