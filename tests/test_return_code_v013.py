import unittest
import test_app


class ReturnCodeTests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_fixed_return_code_independent_of_legacy_lan_pin(self):
        for legacy_pin in (None, "12468"):
            with self.subTest(legacy_pin=legacy_pin):
                self.case.app.config["LAN_PIN"] = legacy_pin
                with self.case.client.session_transaction() as state:
                    state["lan_access"] = True
                self.assertEqual(self.case.start_customer(), "9030")
                self.assertEqual(self.case.post("/intake/exit", {"return_code": "12468"}).status_code, 422)
                self.assertEqual(self.case.post("/intake/exit", {"return_code": "9030"}).status_code, 302)
                self.assertEqual(self.case.client.get("/tasks").status_code, 200)

    def test_current_code_exits_a_customer_session_created_before_upgrade(self):
        self.case.start_customer()
        with self.case.client.session_transaction() as state:
            state["customer_return_digest"] = "legacy-session-digest"
        self.assertEqual(self.case.post("/intake/exit", {"return_code": "9030"}).status_code, 302)
        with self.case.client.session_transaction() as state:
            self.assertNotIn("customer_mode", state)
            self.assertNotIn("customer_return_digest", state)


if __name__ == "__main__":
    unittest.main()
