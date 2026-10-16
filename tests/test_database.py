import copy
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from montek import create_app
from montek.auth import init_auth_schema
from montek.backup import export_data, restore_data
from montek.daily import init_daily_schema
from montek.database import bp, _build_archive
from montek.db import get_db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test", "AUTH_REQUIRED": True,
            "DATABASE": str(self.root/"test.sqlite"), "UPLOAD_FOLDER": str(self.root/"photos")})
        if "database" not in self.app.blueprints:
            self.app.register_blueprint(bp)
        with self.app.app_context():
            connection = get_db()
            init_auth_schema(connection)
            init_daily_schema(connection)
            # Mirrors the new migrations when testing this module in isolation.
            for table, names in (("repairs", ("assigned_user_id",)), ("tasks", ("creator_user_id", "owner_user_id"))):
                existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
                for name in names:
                    if name not in existing:
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} INTEGER REFERENCES users(id)")
            for user_id, role in ((1, "admin"), (2, "technician"), (3, "technician")):
                connection.execute("""INSERT INTO users(id,name,username,password_hash,role,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?)""", (user_id, f"User {user_id}", f"user{user_id}", "hashed-only", role, "2026-10-10", "2026-10-10"))
            connection.execute("INSERT INTO auth_attempts(challenge,failures,first_at) VALUES('test-challenge',1,123)")
            connection.execute("INSERT INTO clients(id,name) VALUES(1,'Client test')")
            connection.execute("""INSERT INTO repairs(id,client,model,problem,due,created_at,client_id,assigned_user_id)
                VALUES(1,'Client test','Appareil test','Test','2026-10-11','2026-10-10T12:00:00',1,3)""")
            connection.execute("""INSERT INTO tasks(id,title,due,created_by,creator_user_id,owner_user_id,owner)
                VALUES(1,'Tâche test','2026-10-11','User 1',1,3,'User 3')""")
            connection.execute("""INSERT INTO daily_templates(id,title,assigned_user_id,created_by,created_at,updated_at)
                VALUES(1,'Ouvrir',3,1,'2026-10-10T12:00:00+00:00','2026-10-10T12:00:00+00:00')""")
            connection.execute("""INSERT INTO daily_completions(template_id,work_date,done_by,completed_at)
                VALUES(1,'2026-10-10',3,'2026-10-10T12:00:00+00:00')""")
            connection.commit()
        self.client = self.app.test_client()
        self.sign_in(1)

    def tearDown(self):
        self.temp.cleanup()

    def sign_in(self, user_id):
        with self.client.session_transaction() as state:
            state.clear()
            state.update(user_id=user_id, auth_version=1, csrf_token="csrf")

    def add_photo(self):
        name = "a"*32+".jpg"
        Image.new("RGB", (20, 16), "blue").save(self.root/"photos"/name)
        Image.new("RGB", (12, 12), "red").save(self.root/"photos"/("b"*32+".jpg"))
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET photo=? WHERE id=1", (name,))
            get_db().execute("INSERT INTO repair_photos(repair_id,photo,created_at) VALUES(1,?,'2026-10-10')", (name,))
            get_db().commit()
        return name

    def test_status_and_manual_integrity_check(self):
        response = self.client.get("/database")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"SQLite", response.data)
        self.assertNotIn(str(self.root).encode(), response.data)
        response = self.client.post("/database/check", data={"csrf_token": "csrf"})
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as state:
            self.assertTrue(state["database_check"]["ok"])
            self.assertEqual(state["database_check"]["relation_errors"], 0)

    def test_snapshot_never_revives_password_recovery_links_or_limits(self):
        with self.app.app_context():
            connection = get_db()
            connection.execute("INSERT INTO password_reset_tokens(token_hash,user_id,expires_at,created_at) VALUES(?,1,9999999999,1)", ("a"*64,))
            connection.execute("INSERT INTO password_reset_attempts(challenge,failures,first_at) VALUES('reset-test',3,1)")
            connection.commit()
            with tempfile.TemporaryDirectory() as directory:
                archive_path, _ = _build_archive(directory)
                with closing(sqlite3.connect(Path(directory)/"montek.sqlite")) as snapshot:
                    for table in ("password_reset_tokens", "password_reset_attempts", "auth_attempts"):
                        self.assertEqual(snapshot.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
                    self.assertEqual(snapshot.execute("SELECT count(*) FROM users").fetchone()[0], 3)
            self.assertEqual(connection.execute("SELECT count(*) FROM password_reset_tokens").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT count(*) FROM password_reset_attempts").fetchone()[0], 1)

    def test_database_admin_only_and_integrity_requires_csrf(self):
        for user_id in (2, 3):
            self.sign_in(user_id)
            self.assertEqual(self.client.get("/database").status_code, 403)
            self.assertEqual(self.client.get("/database/download").status_code, 403)
            self.assertEqual(self.client.post("/database/check", data={"csrf_token": "csrf"}).status_code, 403)
        self.sign_in(1)
        self.assertEqual(self.client.post("/database/check").status_code, 400)

    def test_snapshot_includes_accounts_and_only_referenced_photos(self):
        name = self.add_photo()
        with self.app.app_context():
            with tempfile.TemporaryDirectory() as directory:
                archive_path, download_name = _build_archive(directory)
                self.assertTrue(download_name.startswith("montek-base-"))
                with zipfile.ZipFile(archive_path) as archive:
                    self.assertEqual(set(archive.namelist()), {"montek.sqlite", "photos/"+name, "sauvegarde.json", "LIRE-MOI.txt"})
                    metadata = json.loads(archive.read("sauvegarde.json"))
                    self.assertTrue(metadata["accounts_included"])
                    self.assertEqual(metadata["photos"], [name])
                    snapshot = Path(directory)/"read.sqlite"
                    snapshot.write_bytes(archive.read("montek.sqlite"))
                with closing(sqlite3.connect(snapshot)) as connection:
                    self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                    self.assertEqual(connection.execute("SELECT count(*) FROM users").fetchone()[0], 3)
                    self.assertEqual(connection.execute("SELECT count(*) FROM auth_attempts").fetchone()[0], 0)
                    self.assertEqual(connection.execute("SELECT count(*) FROM daily_completions").fetchone()[0], 1)
                    self.assertEqual(len(connection.execute("SELECT value FROM workshop_meta WHERE key='workshop_id'").fetchone()[0]), 32)

    def test_snapshot_contains_committed_wal_changes(self):
        with self.app.app_context():
            get_db().execute("PRAGMA journal_mode=WAL")
            get_db().execute("UPDATE tasks SET title='Écrit dans le journal' WHERE id=1")
            get_db().commit()
            with tempfile.TemporaryDirectory() as directory:
                archive_path, _ = _build_archive(directory)
                with zipfile.ZipFile(archive_path) as archive:
                    snapshot = Path(directory)/"read.sqlite"
                    snapshot.write_bytes(archive.read("montek.sqlite"))
                with closing(sqlite3.connect(snapshot)) as copied:
                    self.assertEqual(copied.execute("SELECT title FROM tasks WHERE id=1").fetchone()[0], "Écrit dans le journal")

    def test_download_cleanup_happens_after_response_closes(self):
        directories = []
        original = tempfile.TemporaryDirectory
        def create_directory(*args, **kwargs):
            temporary = original(*args, **kwargs)
            directories.append(Path(temporary.name))
            return temporary
        with patch("montek.database.tempfile.TemporaryDirectory", side_effect=create_directory):
            response = self.client.get("/database/download", buffered=False)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/zip")
        self.assertTrue(directories[0].exists())
        with zipfile.ZipFile(io.BytesIO(response.get_data())) as archive:
            self.assertIn("montek.sqlite", archive.namelist())
        response.close()
        self.assertFalse(directories[0].exists())

    def test_missing_photo_or_unsafe_reference_does_not_create_archive(self):
        with self.app.app_context():
            for name in ("a"*32+".jpg", "../secret.key"):
                get_db().execute("UPDATE repairs SET photo=? WHERE id=1", (name,))
                get_db().commit()
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(ValueError):
                        _build_archive(directory)
                    self.assertFalse((Path(directory)/"sauvegarde.zip").exists())

    def test_integrity_check_reports_invalid_relations(self):
        with self.app.app_context():
            connection = get_db()
            connection.execute("PRAGMA foreign_keys=OFF")
            connection.execute("UPDATE tasks SET repair_id=999 WHERE id=1")
            connection.commit()
        response = self.client.post("/database/check", data={"csrf_token": "csrf"})
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as state:
            self.assertFalse(state["database_check"]["ok"])
            self.assertEqual(state["database_check"]["relation_errors"], 1)

    def test_business_json_includes_daily_but_keeps_credentials_out(self):
        with self.app.app_context():
            payload = export_data()
            self.assertNotIn("users", payload["tables"])
            self.assertNotIn("auth_attempts", payload["tables"])
            self.assertNotIn("hashed-only", json.dumps(payload))
            self.assertEqual(payload["workshop_id"], get_db().execute("SELECT value FROM workshop_meta WHERE key='workshop_id'").fetchone()[0])
            self.assertEqual(payload["tables"]["daily_templates"][0]["title"], "Ouvrir")
            self.assertEqual(payload["tables"]["daily_completions"][0]["done_by"], 3)
            restore_data(payload)
            self.assertEqual(get_db().execute("SELECT password_hash FROM users WHERE id=1").fetchone()[0], "hashed-only")
            self.assertEqual(get_db().execute("SELECT assigned_user_id FROM repairs WHERE id=1").fetchone()[0], 3)
            self.assertEqual(get_db().execute("SELECT creator_user_id,owner_user_id FROM tasks WHERE id=1").fetchone()["owner_user_id"], 3)
            self.assertEqual(get_db().execute("SELECT owner FROM tasks WHERE id=1").fetchone()[0], "User 3")
            self.assertEqual(get_db().execute("SELECT done_by FROM daily_completions").fetchone()[0], 3)

    def test_other_workshop_with_identical_user_ids_does_not_reassign(self):
        with self.app.app_context():
            payload = export_data()
            self.assertNotEqual(payload["workshop_id"], "f"*32)
            payload["workshop_id"] = "f"*32
            restore_data(payload)
            for table, names in (("repairs", ("assigned_user_id",)), ("tasks", ("creator_user_id", "owner_user_id")),
                                 ("daily_templates", ("assigned_user_id", "created_by")), ("daily_completions", ("done_by",))):
                row = get_db().execute(f"SELECT * FROM {table}").fetchone()
                for name in names:
                    self.assertIsNone(row[name])
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 3)
            self.assertEqual(get_db().execute("SELECT password_hash FROM users WHERE id=1").fetchone()[0], "hashed-only")
            self.assertEqual(get_db().execute("SELECT owner FROM tasks").fetchone()[0], "")
            self.assertEqual(get_db().execute("SELECT created_by FROM tasks").fetchone()[0], "User 1")

    def test_legacy_metadata_missing_clears_user_references(self):
        with self.app.app_context():
            payload = export_data()
            del payload["workshop_id"]
            restore_data(payload)
            self.assertIsNone(get_db().execute("SELECT assigned_user_id FROM repairs").fetchone()[0])
            self.assertIsNone(get_db().execute("SELECT creator_user_id FROM tasks").fetchone()[0])
            self.assertIsNone(get_db().execute("SELECT created_by FROM daily_templates").fetchone()[0])
            self.assertIsNone(get_db().execute("SELECT done_by FROM daily_completions").fetchone()[0])
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 3)

    def test_invalid_workshop_metadata_is_rejected_before_restore(self):
        with self.app.app_context():
            original = export_data()
            for value in (None, "", "x"*32, "a"*31, "a"*33, 123, ["a"*32]):
                payload = copy.deepcopy(original)
                payload["workshop_id"] = value
                with self.assertRaises(ValueError):
                    restore_data(payload)
                self.assertEqual(get_db().execute("SELECT assigned_user_id FROM repairs").fetchone()[0], 3)

    def test_portable_restore_nulls_missing_users_without_touching_accounts(self):
        with self.app.app_context():
            payload = export_data()
            payload["tables"]["repairs"][0]["assigned_user_id"] = 999
            payload["tables"]["tasks"][0]["owner_user_id"] = 999
            payload["tables"]["daily_templates"][0]["assigned_user_id"] = 999
            payload["tables"]["daily_templates"][0]["created_by"] = 999
            payload["tables"]["daily_completions"][0]["done_by"] = 999
            restore_data(payload)
            self.assertIsNone(get_db().execute("SELECT assigned_user_id FROM repairs").fetchone()[0])
            self.assertIsNone(get_db().execute("SELECT owner_user_id FROM tasks").fetchone()[0])
            self.assertEqual(get_db().execute("SELECT owner FROM tasks").fetchone()[0], "")
            self.assertEqual(get_db().execute("SELECT created_by FROM tasks").fetchone()[0], "User 1")
            self.assertIsNone(get_db().execute("SELECT assigned_user_id FROM daily_templates").fetchone()[0])
            self.assertIsNone(get_db().execute("SELECT done_by FROM daily_completions").fetchone()[0])
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 3)

    def test_legacy_json_without_daily_or_assignment_fields_restores(self):
        with self.app.app_context():
            payload = export_data()
            del payload["tables"]["daily_templates"]
            del payload["tables"]["daily_completions"]
            del payload["tables"]["repairs"][0]["assigned_user_id"]
            for key in ("creator_user_id", "owner_user_id"):
                del payload["tables"]["tasks"][0][key]
            restore_data(payload)
            self.assertEqual(get_db().execute("SELECT count(*) FROM daily_templates").fetchone()[0], 0)
            self.assertIsNone(get_db().execute("SELECT owner_user_id FROM tasks").fetchone()[0])
            self.assertEqual(get_db().execute("SELECT owner FROM tasks").fetchone()[0], "User 3")
            self.assertEqual(get_db().execute("SELECT count(*) FROM users").fetchone()[0], 3)

    def test_invalid_daily_backup_is_atomic(self):
        with self.app.app_context():
            original = export_data()
            changes = [("daily_templates", "title", ""), ("daily_templates", "active", 2),
                       ("daily_completions", "work_date", "2026-02-31"),
                       ("daily_completions", "template_id", 999), ("daily_templates", "created_by", -1)]
            for table,key,value in changes:
                payload = copy.deepcopy(original)
                payload["tables"][table][0][key] = value
                with self.assertRaises(ValueError):
                    restore_data(payload)
                self.assertEqual(get_db().execute("SELECT title FROM daily_templates WHERE id=1").fetchone()[0], "Ouvrir")
                self.assertEqual(get_db().execute("SELECT count(*) FROM daily_completions").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
