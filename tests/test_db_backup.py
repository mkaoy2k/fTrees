"""Whole-database dump and restore helpers. No live PostgreSQL required."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backup_db
import db_backup
import restore_db

CATALOGS = (
    "L10N_US.json",
    "L10N_CN.json",
    "L10N_TW.json",
    "L10N_JP.json",
    "L10N_KR.json",
    "L10N_DE.json",
    "L10N_DK.json",
    "L10N_FR.json",
    "L10N_LT.json",
    "L10N_PL.json",
    "L10N_ES.json",
)
DUMP_KEYS = (
    "db_dump_title",
    "db_dump_help",
    "db_dump_cleanup",
    "db_dump_create",
    "db_dump_created",
    "db_dump_failed",
    "db_dump_available",
    "db_dump_none",
    "db_dump_select",
    "db_dump_size",
    "db_dump_modified",
    "db_dump_warning",
    "db_dump_confirm",
    "db_dump_confirm_help",
    "db_dump_restore",
    "db_dump_restored",
    "db_dump_restore_failed",
    "db_dump_restart",
    "db_dump_tools_missing",
    "db_dump_tools_incompatible",
    "db_dump_busy",
    "db_dump_working",
    "db_dump_safety",
)


def _ok_tools():
    return db_backup.ToolStatus(ok=True, code="ok", message="")


class ImportSideEffectTests(unittest.TestCase):
    def test_importing_cli_modules_does_not_run_pg_dump(self):
        source = (ROOT / "backup_db.py").read_text(encoding="utf-8")
        self.assertIn('if __name__ == "__main__"', source)
        self.assertNotIn("subprocess.run", source)
        restore_source = (ROOT / "restore_db.py").read_text(encoding="utf-8")
        self.assertIn('if __name__ == "__main__"', restore_source)
        self.assertTrue(callable(backup_db.main))
        self.assertTrue(callable(restore_db.main))
        self.assertTrue(callable(restore_db.list_available_backups))

    def test_shared_module_source_never_uses_shell_or_password_flag(self):
        source = (ROOT / "db_backup.py").read_text(encoding="utf-8")
        self.assertIn("shell=False", source)
        self.assertNotIn("shell=True", source)
        self.assertNotIn("--password", source)
        page = (ROOT / "pages" / "12_dbMgmt.py").read_text(encoding="utf-8")
        ui = (ROOT / "db_backup_ui.py").read_text(encoding="utf-8")
        backend = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn("assert_platform_admin", ui)
        self.assertIn("backup_for_admin", ui)
        self.assertIn("restore_for_admin", ui)
        self.assertIn("show_back_end", page)
        self.assertIn("show_whole_database_backup()", page)
        self.assertNotIn("show_whole_database_backup", backend)
        self.assertNotIn("db_backup_ui", backend)
        self.assertIn("db_dump_restore_btn", ui)
        self.assertNotIn("db_dump_restore_latest", ui)
        self.assertNotIn("st.form(", ui)
        self.assertLess(page.index("show_back_end(available_tables)"), page.rindex("show_whole_database_backup()"))

    def test_family_admin_home_does_not_render_whole_database_backup(self):
        backend = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = backend.index("def show_fadmin_content")
        end = backend.index("\ndef ", start + 1)
        home = backend[start:end]
        self.assertIn("show_back_end(available_tables)", home)
        self.assertNotIn("show_whole_database_backup", home)
        self.assertNotIn("db_backup", home)


class PathSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write_dump(self, name, content=b"dump"):
        path = self.folder / name
        path.write_bytes(content)
        return path

    def test_lists_existing_daily_dump_names(self):
        self._write_dump("ftrees-backup-2026-12-29.dump")
        self._write_dump("notes.txt")
        names = [item.name for item in db_backup.list_dumps(self.folder)]
        self.assertEqual(names, ["ftrees-backup-2026-12-29.dump"])

    def test_rejects_path_traversal_and_absolute_names(self):
        self._write_dump("ftrees-backup-2026-12-29.dump")
        for name in (
            "../ftrees-backup-2026-12-29.dump",
            "..\\ftrees-backup-2026-12-29.dump",
            "/tmp/ftrees-backup-2026-12-29.dump",
            "ftrees-backup-2026-12-29.dump/../x.dump",
            "other.dump",
        ):
            with self.assertRaises(db_backup.BackupError):
                db_backup.resolve_dump_in_backup_dir(name, self.folder)

    def test_rejects_symlink_that_points_outside_the_folder(self):
        outside = Path(self.tmp.name).parent / "outside-ftrees.dump"
        outside.write_bytes(b"secret")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        link = self.folder / "ftrees-backup-escape.dump"
        link.symlink_to(outside)
        with self.assertRaises(db_backup.BackupError):
            db_backup.resolve_dump_in_backup_dir(link.name, self.folder)
        listed = [item.name for item in db_backup.list_dumps(self.folder)]
        self.assertNotIn(link.name, listed)

    def test_accepts_a_plain_dump_inside_the_folder(self):
        path = self._write_dump("ftrees-backup-2026-12-28.dump")
        resolved = db_backup.resolve_dump_in_backup_dir(path.name, self.folder)
        self.assertEqual(resolved, path.resolve())

    def test_restore_does_not_strip_a_path_down_to_its_name(self):
        self._write_dump("ftrees-backup-2026-12-28.dump")
        with patch.object(db_backup, "_ensure_tools", return_value=_ok_tools()), patch.object(
            db_backup, "validate_dump"
        ) as validate:
            with self.assertRaises(db_backup.BackupError):
                db_backup.restore_database(
                    "nested/ftrees-backup-2026-12-28.dump",
                    data_dir=self.folder,
                    restrict_to_backup_dir=True,
                )
        validate.assert_not_called()


class ConnectionAndCommandTests(unittest.TestCase):
    def test_password_stays_in_the_environment_not_argv(self):
        fixture = "fixture" + "-value"
        params = {
            "host": "localhost",
            "port": "5432",
            "dbname": "ftrees",
            "user": "ftrees",
            "password": fixture,
            "sslmode": "",
        }
        env = db_backup._client_env(params)
        args = db_backup._conn_args(params)
        self.assertEqual(env["PGPASSWORD"], fixture)
        self.assertNotIn(fixture, args)
        self.assertNotIn(fixture, " ".join(args))

    def test_database_url_overrides_discrete_settings(self):
        encoded = "p" + "%40" + "ss"
        url = "postgresql://alice:" + encoded + "@dbhost:6543/family"
        with patch.object(db_backup.config, "database_url", url):
            params = db_backup.connection_params()
        self.assertEqual(params["host"], "dbhost")
        self.assertEqual(params["port"], "6543")
        self.assertEqual(params["dbname"], "family")
        self.assertEqual(params["user"], "alice")
        self.assertEqual(params["password"], "p" + "@" + "ss")

    def test_redact_removes_the_password_from_client_output(self):
        fixture = "fixture" + "-value"
        text = db_backup._redact("failed for " + fixture, fixture)
        self.assertNotIn(fixture, text)
        self.assertIn("***", text)


class AtomicBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.params = {
            "host": "localhost",
            "port": "5432",
            "dbname": "ftrees",
            "user": "ftrees",
            "password": "pw",
            "sslmode": "",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_failed_dump_leaves_the_existing_same_day_file(self):
        dest = self.folder / "ftrees-backup-2026-12-29.dump"
        dest.write_bytes(b"good-dump")

        def fake_run(cmd, env, timeout=None):
            partial = Path(cmd[cmd.index("-f") + 1])
            partial.write_bytes(b"partial")
            result = MagicMock()
            result.returncode = 1
            result.stderr = "boom"
            result.stdout = ""
            return result

        with patch.object(db_backup, "_run", side_effect=fake_run):
            with self.assertRaises(db_backup.BackupError):
                db_backup._atomic_dump(dest, self.params)
        self.assertEqual(dest.read_bytes(), b"good-dump")
        self.assertFalse((self.folder / "ftrees-backup-2026-12-29.dump.partial").exists())

    def test_successful_dump_replaces_the_same_day_file_atomically(self):
        dest = self.folder / "ftrees-backup-2026-12-29.dump"
        dest.write_bytes(b"old")

        def fake_run(cmd, env, timeout=None):
            self.assertNotIn("pw", cmd)
            self.assertEqual(env["PGPASSWORD"], "pw")
            self.assertFalse(any(part == "shell" for part in cmd))
            partial = Path(cmd[cmd.index("-f") + 1])
            self.assertTrue(str(partial).endswith(".partial"))
            partial.write_bytes(b"new-dump")
            result = MagicMock()
            result.returncode = 0
            result.stderr = ""
            result.stdout = ""
            return result

        with patch.object(db_backup, "_run", side_effect=fake_run):
            db_backup._atomic_dump(dest, self.params)
        self.assertEqual(dest.read_bytes(), b"new-dump")
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)

    def test_second_backup_the_same_day_keeps_the_earlier_file(self):
        earlier = self.folder / "ftrees-backup-2026-12-29.dump"
        earlier.write_bytes(b"first")
        when = datetime(2026, 12, 29, 15, 4, 5)
        name = db_backup.next_dump_name(self.folder, when)
        self.assertEqual(name, "ftrees-backup-2026-12-29-150405.dump")
        self.assertEqual(earlier.read_bytes(), b"first")

    def test_cleanup_keeps_the_current_dump_and_removes_old_ones(self):
        current = self.folder / "ftrees-backup-2026-12-29.dump"
        old = self.folder / "ftrees-backup-2026-01-01.dump"
        current.write_bytes(b"now")
        old.write_bytes(b"old")
        old_time = (datetime.now() - timedelta(days=40)).timestamp()
        os.utime(old, (old_time, old_time))
        removed = db_backup.cleanup_old_backups(self.folder, keep_path=current, days=30)
        self.assertEqual(removed, [old.name])
        self.assertTrue(current.exists())
        self.assertFalse(old.exists())


class RestoreSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.dump = self.folder / "ftrees-backup-2026-12-29.dump"
        self.dump.write_bytes(b"archive")

    def tearDown(self):
        self.tmp.cleanup()

    def test_restore_aborts_when_safety_backup_fails_and_keeps_the_source_dump(self):
        with patch.object(db_backup, "_ensure_tools", return_value=_ok_tools()), patch.object(
            db_backup, "validate_dump"
        ), patch.object(
            db_backup, "connection_params", return_value={
                "host": "localhost", "port": "5432", "dbname": "ftrees",
                "user": "ftrees", "password": "pw", "sslmode": "",
            }
        ), patch.object(db_backup, "_atomic_dump", side_effect=db_backup.BackupError("disk full")), patch.object(
            db_backup, "_restore_dump_file"
        ) as restore_file:
            with self.assertRaises(db_backup.BackupError) as raised:
                db_backup.restore_database(self.dump, data_dir=self.folder)
        self.assertIn("safety backup", str(raised.exception))
        restore_file.assert_not_called()
        self.assertEqual(self.dump.read_bytes(), b"archive")

    def test_restore_does_not_overwrite_the_dump_being_restored(self):
        written = []

        def fake_dump(dest, params):
            written.append(Path(dest).name)
            Path(dest).write_bytes(b"safety")
            return dest

        with patch.object(db_backup, "_ensure_tools", return_value=_ok_tools()), patch.object(
            db_backup, "validate_dump"
        ), patch.object(
            db_backup, "connection_params", return_value={
                "host": "localhost", "port": "5432", "dbname": "ftrees",
                "user": "ftrees", "password": "pw", "sslmode": "",
            }
        ), patch.object(db_backup, "_atomic_dump", side_effect=fake_dump), patch.object(
            db_backup, "_restore_dump_file"
        ), patch.object(db_backup, "reset_app_state"):
            result = db_backup.restore_database(
                self.dump.name,
                data_dir=self.folder,
                restrict_to_backup_dir=True,
            )
        self.assertEqual(self.dump.read_bytes(), b"archive")
        self.assertTrue(written)
        self.assertNotEqual(written[0], self.dump.name)
        self.assertIn("prerestore", result["safety_name"])

    def test_ui_restore_rejects_a_path_outside_the_folder(self):
        with patch.object(db_backup, "_ensure_tools", return_value=_ok_tools()):
            with self.assertRaises(db_backup.BackupError):
                db_backup.restore_database(
                    "../secret.dump",
                    data_dir=self.folder,
                    restrict_to_backup_dir=True,
                )

    def test_invalid_dump_does_not_take_a_safety_backup(self):
        with patch.object(db_backup, "_ensure_tools", return_value=_ok_tools()), patch.object(
            db_backup, "validate_dump", side_effect=db_backup.BackupError("not a dump")
        ), patch.object(db_backup, "_atomic_dump") as dump:
            with self.assertRaises(db_backup.BackupError):
                db_backup.restore_database(self.dump, data_dir=self.folder)
        dump.assert_not_called()
        self.assertEqual(self.dump.read_bytes(), b"archive")

    def test_restore_sql_bounds_locks_and_drops_unknown_settings(self):
        sql = "\n".join([
            "-- header",
            "BEGIN;",
            "SET statement_timeout = 0;",
            "SET lock_timeout = 0;",
            "SET transaction_timeout = 0;",
            "SET client_encoding = 'UTF8';",
            "CREATE TABLE marker (note text);",
            "SET lock_timeout = 0;",
            "COMMIT;",
            "",
        ]).encode("utf-8")
        prepared = db_backup.prepare_restore_sql(
            sql,
            known_settings={"statement_timeout", "lock_timeout", "client_encoding"},
        )
        self.assertIsInstance(prepared, bytes)
        self.assertIn(b"SET lock_timeout = '15000ms';", prepared)
        self.assertNotIn(b"SET lock_timeout = 0;", prepared.split(b"CREATE TABLE", 1)[0])
        self.assertNotIn(b"transaction_timeout", prepared)
        self.assertIn(b"SET lock_timeout = 0;", prepared.split(b"CREATE TABLE", 1)[1])
        self.assertIn(b"BEGIN;", prepared)
        self.assertIn(b"COMMIT;", prepared)

    def test_restore_sql_keeps_crlf_and_chinese_text(self):
        chinese = "王小明".encode("utf-8")
        sql = (
            b"-- header\r\n"
            b"BEGIN;\r\n"
            b"SET lock_timeout = 0;\r\n"
            b"SET transaction_timeout = 0;\r\n"
            b"COPY marker (note) FROM stdin;\r\n"
            + chinese + b"\r\n"
            b"\\.\r\n"
            b"COMMIT;\r\n"
        )
        prepared = db_backup.prepare_restore_sql(
            sql,
            known_settings={"lock_timeout"},
        )
        self.assertIn(b"SET lock_timeout = '15000ms';\r\n", prepared)
        self.assertIn(chinese + b"\r\n", prepared)
        self.assertNotIn(b"transaction_timeout", prepared)
        self.assertEqual(prepared.count(b"\r\n"), sql.count(b"\r\n") - 1)

    def test_restore_command_uses_single_transaction_and_clean(self):
        captured = []

        def fake_run(cmd, env, timeout=None, stdin_bytes=None):
            captured.append({"cmd": cmd, "env": env, "stdin": stdin_bytes})
            result = MagicMock()
            result.returncode = 0
            result.stderr = b""
            result.stdout = b"BEGIN;\nSET lock_timeout = 0;\nCOMMIT;\n" if cmd[0] == "pg_restore" else b""
            return result

        params = {
            "host": "localhost", "port": "5432", "dbname": "ftrees",
            "user": "ftrees", "password": "pw", "sslmode": "",
        }
        with patch.object(db_backup, "_run", side_effect=fake_run), patch.object(
            db_backup, "_known_server_settings", return_value={"lock_timeout"}
        ):
            db_backup._restore_dump_file(self.dump, params)
        restore_cmd = captured[0]["cmd"]
        self.assertEqual(restore_cmd[0], "pg_restore")
        self.assertIn("--single-transaction", restore_cmd)
        self.assertIn("--clean", restore_cmd)
        self.assertIn("--if-exists", restore_cmd)
        self.assertIn("--exit-on-error", restore_cmd)
        self.assertNotIn("pw", restore_cmd)
        psql_cmd = captured[1]["cmd"]
        self.assertEqual(psql_cmd[0], "psql")
        self.assertIn("ON_ERROR_STOP=1", psql_cmd)
        self.assertNotIn("pw", psql_cmd)
        self.assertEqual(captured[1]["env"]["PGPASSWORD"], "pw")
        self.assertIsInstance(captured[1]["stdin"], bytes)
        self.assertIn(b"SET lock_timeout = '15000ms';", captured[1]["stdin"])


class AdminGateTests(unittest.TestCase):
    def test_backup_for_admin_requires_platform_admin(self):
        session = {"authenticated": True, "user_state": 1}
        fake_st = MagicMock()
        fake_st.session_state = session
        with patch.dict(sys.modules, {"streamlit": fake_st}):
            with self.assertRaises(db_backup.PermissionDenied):
                db_backup.backup_for_admin()
            session["user_state"] = 0
            with self.assertRaises(db_backup.PermissionDenied):
                db_backup.restore_for_admin("ftrees-backup-2026-12-29.dump")
            session["authenticated"] = False
            session["user_state"] = 2
            with self.assertRaises(db_backup.PermissionDenied):
                db_backup.list_dumps_for_admin()

    def test_platform_admin_may_list_dumps(self):
        session = {"authenticated": True, "user_state": 2}
        fake_st = MagicMock()
        fake_st.session_state = session
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ftrees-backup-2026-12-29.dump").write_bytes(b"x")
            with patch.dict(sys.modules, {"streamlit": fake_st}):
                dumps = db_backup.list_dumps_for_admin(folder)
        self.assertEqual([item.name for item in dumps], ["ftrees-backup-2026-12-29.dump"])


class ToolCheckTests(unittest.TestCase):
    def test_missing_client_tools_return_a_clear_status(self):
        with patch.object(db_backup.shutil, "which", return_value=None):
            status = db_backup.check_client_tools()
        self.assertFalse(status.ok)
        self.assertEqual(status.code, "missing")
        self.assertIn("pg_dump", status.message)

    def test_older_client_than_server_is_incompatible(self):
        with patch.object(db_backup.shutil, "which", return_value="/usr/bin/pg_dump"), patch.object(
            db_backup, "_tool_version", return_value=("pg_dump (PostgreSQL) 15.0", 15)
        ), patch.object(db_backup, "_server_version", return_value=("160016", 16)):
            status = db_backup.check_client_tools()
        self.assertFalse(status.ok)
        self.assertEqual(status.code, "incompatible")


class CatalogTests(unittest.TestCase):
    def test_every_catalog_has_the_dump_keys(self):
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(us["db_dump_title"], "Whole database backup")
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(tw["db_dump_help"], "將整個 PostgreSQL 資料庫備份成一個檔案。")
        self.assertNotIn("db_dump_latest_confirm", tw)
        self.assertNotIn("db_dump_restore_latest", us)
        self.assertIn("psql", us["db_dump_tools_missing"])
        self.assertEqual(tw["db_dump_title"], "完整資料庫備份")
        self.assertEqual(tw["db_dump_create"], "建立完整備份")
        self.assertEqual(tw["db_dump_restore"], "還原資料庫")
        self.assertEqual(tw["db_dump_safety"], "還原前自動備份")
        cn = json.loads((ROOT / "L10N_CN.json").read_text(encoding="utf-8"))
        self.assertEqual(cn["db_dump_title"], "完整数据库备份")
        self.assertEqual(cn["db_dump_safety"], "还原前自动备份")
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in DUMP_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            self.assertTrue(all(data[key] for key in DUMP_KEYS), name)


class CliArgumentTests(unittest.TestCase):
    def test_restore_cli_without_args_prints_usage(self):
        with patch.object(sys, "argv", ["restore_db.py"]), patch.object(
            restore_db, "load_dotenv"
        ), patch.object(restore_db, "reload_db_config"):
            with self.assertRaises(SystemExit) as raised:
                restore_db.main()
        self.assertEqual(raised.exception.code, 1)

    def test_restore_list_does_not_need_a_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ftrees-backup-2026-12-29.dump").write_bytes(b"x")
            with patch.object(sys, "argv", ["restore_db.py", "--list"]), patch.object(
                restore_db, "load_dotenv"
            ), patch.object(restore_db, "reload_db_config"), patch.object(
                restore_db, "backup_dir", return_value=folder
            ), patch.object(restore_db, "list_dumps", return_value=db_backup.list_dumps(folder)):
                with self.assertRaises(SystemExit) as raised:
                    restore_db.main()
        self.assertEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
