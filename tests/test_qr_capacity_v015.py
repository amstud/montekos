import io
import json
import unittest

import test_app
from montek.backup import export_data
from montek.db import get_db
from montek.qr_ids import MAX_REPAIR_ID, normalize_repair_id, parse_repair_id
from montek.services import one


class QRCapacityTests(unittest.TestCase):
    def setUp(self):
        self.case = test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def add_large_dossiers(self):
        ids = (10000, 123456, 9007199254740993, int(MAX_REPAIR_ID))
        with self.case.app.app_context():
            original = dict(one("repairs", 1))
            columns = tuple(original)
            query = f"INSERT INTO repairs ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
            for identifier in ids:
                values = {**original, "id": identifier, "model": f"QR appareil {identifier}"}
                get_db().execute(query, tuple(values[key] for key in columns))
            get_db().commit()
        return ids

    def test_minimum_four_digit_display_has_no_four_digit_limit(self):
        for identifier in self.add_large_dossiers():
            with self.subTest(identifier=identifier):
                result = self.case.post("/qr/resolve", {"payload": f"MONTEK:DEVICE:{identifier}"})
                self.assertEqual(result.status_code, 302)
                self.assertEqual(result.location, f"/repairs/{identifier}")
                for endpoint in ("label", "receipt"):
                    response = self.case.client.get(f"/repairs/{identifier}/{endpoint}")
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(f"#{identifier}", response.get_data(as_text=True))
                    self.assertIn(f"MONTEK:DEVICE:{identifier}", response.get_data(as_text=True))
                qr = self.case.client.get(f"/qr/image?payload=MONTEK:DEVICE:{identifier}")
                self.assertEqual(qr.status_code, 200)
                self.assertIn(b"<svg", qr.data)
                summary = self.case.client.get(f"/repairs/{identifier}/summary")
                self.assertEqual(summary.status_code, 200)
                self.assertEqual(summary.json["id"], str(identifier))

    def test_large_location_qr_and_leading_zero_device_qr_are_exact(self):
        identifier = self.add_large_dossiers()[-1]
        response = self.case.post("/qr/resolve", {"payload": "MONTEK:LOCATION:B2", "repair_id": str(identifier)})
        self.assertEqual(response.location, f"/repairs/{identifier}")
        with self.case.app.app_context():
            self.assertEqual(one("repairs", identifier)["location"], "B2")
            self.assertEqual(one("repairs", 1)["location"], "A1")
        response = self.case.post("/qr/resolve", {"payload": "MONTEK:DEVICE:00010000"})
        self.assertEqual(response.location, "/repairs/10000")

    def test_out_of_range_and_malformed_ids_are_rejected_before_sqlite(self):
        for value in ("0", "000", "-1", "+1", "1e4", "1.0", "١", "9223372036854775808", "9" * 100):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_repair_id(value)
                response = self.case.post("/qr/resolve", {"payload": f"MONTEK:DEVICE:{value}"})
                self.assertNotEqual(response.status_code, 500)
                self.assertNotEqual(response.location, f"/repairs/{value}")
                image = self.case.client.get(f"/qr/image?payload=MONTEK:DEVICE:{value}")
                self.assertEqual(image.status_code, 400)
        self.assertEqual(normalize_repair_id("000123456"), "123456")
        self.assertEqual(parse_repair_id(MAX_REPAIR_ID), int(MAX_REPAIR_ID))
        self.assertEqual(self.case.client.get("/repairs/9223372036854775808/label").status_code, 404)

    def test_backup_restores_the_full_qr_identifier_range(self):
        ids = self.add_large_dossiers()
        with self.case.app.app_context():
            payload = export_data()
            for identifier in ids:
                get_db().execute("DELETE FROM repairs WHERE id=?", (identifier,))
            get_db().commit()
        response = self.case.post("/restore", {"confirm": "RESTAURER", "backup": (io.BytesIO(json.dumps(payload).encode()), "qr-backup.json")})
        self.assertEqual(response.status_code, 302)
        with self.case.app.app_context():
            for identifier in ids:
                self.assertEqual(one("repairs", identifier)["model"], f"QR appareil {identifier}")

    def test_tasks_and_repair_parts_link_exact_large_dossier(self):
        identifier = str(self.add_large_dossiers()[-1])
        task = self.case.post("/tasks", {"repair_id": identifier, "title": "Vérifier connecteur", "due": "2030-01-01", "priority": "normal"})
        part = self.case.post("/stock/order", {"kind": "repair", "repair_id": identifier, "part_name": "Écran iPhone 14", "reference": "LCD-14", "qty": "1", "cost": "70"})
        self.assertEqual(task.status_code, 302)
        self.assertEqual(part.status_code, 302)
        with self.case.app.app_context():
            self.assertEqual(one("tasks", 1)["repair_id"], int(identifier))
            self.assertEqual(one("orders", 1)["repair_id"], int(identifier))
        for url, data in (("/tasks", {"title": "Rejetée", "due": "2030-01-01", "priority": "normal"}), ("/stock/order", {"kind": "repair", "part_name": "Rejetée", "qty": "1"})):
            response = self.case.post(url, {**data, "repair_id": "9223372036854775808"})
            self.assertNotEqual(response.status_code, 500)
        with self.case.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
