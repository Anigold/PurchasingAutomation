"""Database configuration, command injection, and actual application startup."""

import io
import sqlite3
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from purchasing_automation.__main__ import main
from purchasing_automation.application import create_cli
from purchasing_automation.config import ConfigurationError, load_config
from purchasing_automation.database import Database
from purchasing_automation.domain import ToDo
from tests.helpers import CLITestCase


class DatabaseIntegrationTests(CLITestCase):
    def setUp(self):
        super().setUp()
        self.path = self.root / "settings.toml"
        self.path.write_text('[paths]\ndata_dir="runtime"\ndatabase_file="db/records.sqlite3"\n'
                             '[database]\ntimeout_seconds=2.5\n', encoding="utf-8")

    def test_database_configuration_has_resolved_paths_and_does_not_create_files(self):
        default = load_config(cwd=self.root, environ={})
        self.assertEqual(default.database.file, default.data_dir / "purchasing.sqlite3")
        config = load_config(self.path, environ={})
        self.assertEqual(config.database.file, self.root / "db/records.sqlite3")
        self.assertEqual(config.database.timeout_seconds, 2.5)
        self.assertFalse(config.database.file.parent.exists())
        for value in ['0', '-1', 'true', '"five"', 'inf', 'nan']:
            self.path.write_text(f'[database]\ntimeout_seconds={value}\n', encoding="utf-8")
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                load_config(self.path, environ={})

    def test_db_command_uses_explicit_service_and_initialization_preserves_data(self):
        self.assertEqual(self.cli.execute("db").exit_code, 1)
        database = Database(load_config(self.path, environ={}).database)
        with database.session() as session:
            session.tasks.save(ToDo("custom", "Existing record"))
        with create_cli(self.config, services={"database": database}) as cli:
            for args in [[], ["--status"], ["--init"]]:
                result = cli.execute("db", args)
                self.assertEqual(result.exit_code, 0)
                self.assertEqual(result.payload["Tasks"], 1)
                self.assertEqual(result.payload["File"], database.config.file)
            self.assertEqual(cli.execute("db", ["--bad"]).exit_code, 2)
            self.assertEqual(cli.execute("db", ["--init", "--status"]).exit_code, 2)

    def test_direct_and_piped_commands_initialize_and_use_the_configured_database(self):
        for args in [["db", "--init"], ["db", "--status"]]:
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = main(["--config", str(self.path), *args])
            self.assertEqual(status, 0, stderr.getvalue())
            self.assertIn("Schema version", stdout.getvalue())
            self.assertIn(str(self.root / "db/records.sqlite3"), stdout.getvalue())
        stdout = io.StringIO()
        with patch("sys.stdin", io.StringIO("db\nexit\n")):
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--config", str(self.path)]), 0)
        self.assertIn("Schema version", stdout.getvalue())

    def test_startup_database_failure_is_reported_without_traceback(self):
        file = self.root / "db/records.sqlite3"
        file.parent.mkdir()
        with sqlite3.connect(file) as connection:
            connection.execute("PRAGMA user_version = 999")
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = main(["--config", str(self.path), "db"])
        self.assertEqual(status, 2)
        self.assertIn("newer than supported", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())
