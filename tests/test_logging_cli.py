import io
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from unittest.mock import patch

from purchasing_automation.__main__ import main
from purchasing_automation.application import create_cli
from purchasing_automation.cli import CLIConfig, Command, CommandResult
from purchasing_automation.config import load_config
from purchasing_automation.logging import LoggingConfigurationError
from tests.logging_helpers import LoggingTestCase


class LoggingIntegrationTests(LoggingTestCase):
    def setUp(self):
        super().setUp()
        self.cli_config = CLIConfig(history_file=self.root / "history", history_enabled=False)

    def test_closing_cli_does_not_stop_application_owned_logging(self):
        with self.manager() as manager:
            cli = create_cli(self.cli_config, services={"logging": manager})
            cli.execute("about")
            cli.close()
            self.assertTrue(manager.started)
            manager.get_logger("background_job").info("Logging continues after the CLI closes")
            manager.flush()
            self.assertIn("Logging continues after the CLI closes", self.text())

    def test_application_logs_command_needs_an_explicit_logging_service(self):
        with create_cli(self.cli_config) as cli:
            result = cli.execute("logs")
            self.assertEqual(result.exit_code, 1)
            self.assertIn("Service 'logging' is not configured", result.payload)

    def test_command_lifecycle_records_duration_severity_and_handles_returned_errors(self):
        class Failure(Command):
            name = "failure"

            def command(self, args):
                return CommandResult.error("Vendor connection unavailable")

        with self.manager() as manager:
            with create_cli(self.cli_config, services={"logging": manager}) as cli:
                cli.register_command(Failure)
                cli.execute("about")
                cli.execute("about", ["--bad", "a-private-argument"])
                cli.execute("failure")
            manager.flush()
            text = self.text()
            self.assertIn("Executing command about", text)
            self.assertIn("duration=", text)
            self.assertIn("WARNING", text)
            self.assertIn("status=2", text)
            self.assertIn("ERROR", text)
            self.assertIn("Vendor connection unavailable", text)
            self.assertNotIn("a-private-argument", text)
            self.assertIn("CLI closed", text)

    def test_unexpected_command_failure_and_cleanup_failure_are_logged(self):
        class Broken(Command):
            name = "broken"

            def command(self, args):
                raise ValueError("Broken vendor response")

        def broken_cleanup():
            raise RuntimeError("Browser cleanup failed")

        with self.manager() as manager:
            with create_cli(self.cli_config, services={"logging": manager}) as cli:
                cli.register_command(Broken)
                cli.register_cleanup(broken_cleanup)
                self.assertEqual(cli.execute("broken").exit_code, 1)
            manager.flush()
            text = self.text()
            self.assertIn("ValueError: Broken vendor response", text)
            self.assertIn("RuntimeError: Browser cleanup failed", text)
            self.assertIn("cleanup_errors=1", text)

    def test_logs_command_reads_tail_and_reports_settings(self):
        with self.manager() as manager, create_cli(self.cli_config, services={"logging": manager}) as cli:
            manager.get_logger("orders").warning("Minimum order not met")
            result = cli.execute("logs", ["--lines", "10"])
            self.assertEqual(result.exit_code, 0)
            self.assertEqual(result.target, "side")
            self.assertIn("Minimum order not met", result.payload)
            status = cli.execute("logs", ["--status"])
            self.assertEqual(status.payload["Session"], manager.session_id)
            self.assertEqual(status.payload["Rotated backups"], 3)
            self.assertFalse(status.payload["Console enabled"])
            for count in ["0", "1001", "bad"]:
                self.assertEqual(cli.execute("logs", ["-n", count]).exit_code, 2)

    def test_configuration_supports_logging_settings_and_rejects_invalid_values(self):
        path = self.root / "settings.toml"
        path.write_text('[logging]\nlevel="debug"\nconsole_level="warning"\nconsole_enabled=true\n'
                        'max_bytes=5000\nbackup_count=4\n', encoding="utf-8")
        config = load_config(path, environ={})
        self.assertEqual((config.logging.level, config.logging.console_level), ("DEBUG", "WARNING"))
        self.assertTrue(config.logging.console_enabled)
        self.assertEqual((config.logging.max_bytes, config.logging.backup_count), (5000, 4))
        for settings in [{"console_level": "LOUD"}, {"console_enabled": "false"}, {"max_bytes": 0},
                         {"backup_count": 0}, {"backup_count": True}]:
            with self.subTest(settings=settings):
                with self.assertRaises(LoggingConfigurationError):
                    replace(self.config, **settings)

    def test_direct_and_piped_output_keep_logs_on_stderr(self):
        path = self.root / "settings.toml"
        path.write_text('[paths]\ndata_dir="runtime"\n[logging]\nconsole_enabled=true\n', encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(main(["--config", str(path), "about"]), 0)
        self.assertIn("Application", stdout.getvalue())
        self.assertNotIn("Executing command", stdout.getvalue())
        self.assertIn("Executing command about", stderr.getvalue())
        self.assertIn("Logging stopped", (self.root / "runtime/logs/purchasing.log").read_text())
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO("about\nexit\n")):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(main(["--config", str(path)]), 0)
        self.assertIn("Application", stdout.getvalue())
        self.assertNotIn("Executing command", stdout.getvalue())
        self.assertIn("Executing command about", stderr.getvalue())

    def test_default_file_logging_keeps_direct_and_piped_command_output_clear(self):
        path = self.root / "settings.toml"
        path.write_text('[paths]\ndata_dir="runtime"\n', encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(main(["--config", str(path), "about"]), 0)
        self.assertIn("Application", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO("about\nexit\n")):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(main(["--config", str(path)]), 0)
        self.assertIn("Application", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        logged = (self.root / "runtime/logs/purchasing.log").read_text()
        self.assertIn("Executing command about", logged)
        self.assertIn("Logging stopped", logged)
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            self.assertEqual(main(["--config", str(path), "about", "--bad"]), 2)
        self.assertIn("unrecognized arguments", stderr.getvalue())
        self.assertNotIn("Executing command", stderr.getvalue())

    def test_reported_craftable_download_failures_are_written_to_the_file(self):
        from purchasing_automation.database import Database
        from purchasing_automation.integrations.craftable import DownloadResult
        from purchasing_automation.orchestration import CraftableSynchronization

        class UnavailableSource:
            def store_names(self):
                return ["Triphammer"]

            def download_orders(self, stores, vendors):
                yield DownloadResult("Triphammer", "Supplier", "failed", message="Order table missing")

        messages = []
        with self.manager() as manager, manager.subscribe(messages.append):
            workflow = CraftableSynchronization(Database(self.root / "db.sqlite3"), UnavailableSource(),
                                               self.root / "snapshots")
            self.assertEqual(workflow.sync_orders().exit_code, 1)
        self.assertEqual(messages, [])
        self.assertIn("Triphammer/Supplier: failed. Order table missing", self.text())
        self.assertIn("1 failed", self.text())
