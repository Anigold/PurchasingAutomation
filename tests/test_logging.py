import io
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from purchasing_automation.__main__ import main
from purchasing_automation.application import create_cli
from purchasing_automation.cli import Command, CommandResult
from purchasing_automation.config import CLIConfig, ConfigurationError, load_config
from purchasing_automation.logging_setup import LogManager, get_logger, read_log_tail


class LoggingTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = CLIConfig(data_dir=self.root, history_enabled=False)

    def manager(self, **settings):
        manager = LogManager(replace(self.config, **settings))
        self.addCleanup(manager.close)
        return manager

    def text(self):
        return self.config.log_file.read_text(encoding="utf-8")

    def test_constructing_manager_and_named_logger_does_not_write_files(self):
        manager = self.manager()
        self.assertIs(manager.get_logger("vendor"), get_logger("purchasing_automation.vendor"))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_child_loggers_have_independent_console_and_file_thresholds(self):
        manager = self.manager(log_level="DEBUG", log_console_level="WARNING")
        messages = []
        with manager, manager.console(messages.append):
            logger = get_logger("vendors.sysco")
            logger.debug("File diagnostics")
            logger.info("File progress")
            logger.warning("Delivery is late")
            manager.flush()
            text = self.text()
            self.assertIn("File diagnostics", text)
            self.assertIn("File progress", text)
            self.assertIn("purchasing_automation.vendors.sysco", text)
            self.assertIn(manager.session_id, text)
            self.assertEqual(len(messages), 1)
            self.assertIn("WARNING", messages[0])
            self.assertIn("Delivery is late", messages[0])

    def test_console_can_be_more_verbose_than_the_file(self):
        manager = self.manager(log_level="ERROR", log_console_level="DEBUG")
        messages = []
        with manager, manager.console(messages.append):
            manager.get_logger("orders").debug("Console diagnostics")
            manager.get_logger("orders").error("Failed to connect")
            manager.flush()
            self.assertNotIn("Console diagnostics", self.text())
            self.assertIn("Failed to connect", self.text())
            self.assertTrue(any("Console diagnostics" in message for message in messages))

    def test_traceback_is_in_the_file_but_not_the_console(self):
        manager = self.manager()
        messages = []
        with manager, manager.console(messages.append):
            try:
                raise RuntimeError("A useful diagnostic")
            except RuntimeError:
                manager.get_logger("craftable").exception("Order download failed")
            manager.flush()
            self.assertIn("Traceback (most recent call last)", self.text())
            self.assertIn("RuntimeError: A useful diagnostic", self.text())
            self.assertEqual(len(messages), 1)
            self.assertIn("Order download failed", messages[0])
            self.assertNotIn("Traceback", messages[0])
            self.assertNotIn("A useful diagnostic", messages[0])

    def test_rotation_keeps_only_the_configured_backups(self):
        manager = self.manager(log_max_bytes=700, log_backup_count=2)
        with manager:
            for index in range(30):
                manager.get_logger("orders").info("record-%02d %s", index, "x" * 100)
            manager.flush()
            self.assertIn("record-29", self.text())
        files = sorted(path.name for path in self.config.log_file.parent.iterdir())
        self.assertEqual(files, ["purchasing.log", "purchasing.log.1", "purchasing.log.2"])

    def test_repeated_start_and_close_do_not_duplicate_handlers(self):
        logger = get_logger("purchasing_automation")
        old_handlers, old_level, old_propagate = list(logger.handlers), logger.level, logger.propagate
        manager = self.manager()
        manager.start()
        manager.start()
        manager.get_logger("orders").info("Exactly one copy")
        manager.close()
        manager.close()
        self.assertEqual(self.text().count("Exactly one copy"), 1)
        self.assertEqual(logger.handlers, old_handlers)
        self.assertEqual((logger.level, logger.propagate), (old_level, old_propagate))
        with self.manager() as next_session:
            self.assertNotEqual(manager.session_id, next_session.session_id)

    def test_second_manager_cannot_duplicate_an_active_configuration(self):
        with self.manager():
            with self.assertRaisesRegex(RuntimeError, "already configured"):
                self.manager().start()

    def test_subscriptions_detach_and_failed_displays_do_not_interrupt_logging(self):
        manager = self.manager()
        messages = []

        def disconnected(message):
            raise RuntimeError("Display closed")

        with manager:
            with manager.console(messages.append), manager.console(disconnected):
                get_logger("orders").info("Visible")
            get_logger("orders").info("File only")
            manager.flush()
        self.assertEqual(len(messages), 1)
        self.assertIn("Visible", messages[0])
        self.assertIn("File only", self.text())

    def test_worker_threads_write_complete_records(self):
        with self.manager(log_max_bytes=1_000_000) as manager:
            logger = manager.get_logger("worker")
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda number: logger.info("worker-record-%03d", number), range(80)))
            manager.flush()
            lines = self.text().splitlines()
            for number in range(80):
                self.assertEqual(sum(f"worker-record-{number:03d}" in line for line in lines), 1)

    def test_command_lifecycle_records_duration_severity_and_handles_returned_errors(self):
        class Failure(Command):
            name = "failure"

            def command(self, args):
                return CommandResult.error("Vendor connection unavailable")

        with self.manager() as manager:
            with create_cli(self.config, log_manager=manager) as cli:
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
            with create_cli(self.config, log_manager=manager) as cli:
                cli.register_command(Broken)
                cli.register_cleanup(broken_cleanup)
                self.assertEqual(cli.execute("broken").exit_code, 1)
            manager.flush()
            text = self.text()
            self.assertIn("ValueError: Broken vendor response", text)
            self.assertIn("RuntimeError: Browser cleanup failed", text)
            self.assertIn("cleanup_errors=1", text)

    def test_logs_command_reads_tail_and_reports_settings(self):
        with self.manager() as manager, create_cli(self.config, log_manager=manager) as cli:
            manager.get_logger("orders").warning("Minimum order not met")
            result = cli.execute("logs", ["--lines", "10"])
            self.assertEqual(result.exit_code, 0)
            self.assertEqual(result.target, "side")
            self.assertIn("Minimum order not met", result.payload)
            status = cli.execute("logs", ["--status"])
            self.assertEqual(status.payload["Session"], manager.session_id)
            self.assertEqual(status.payload["Rotated backups"], 3)
            for count in ["0", "1001", "bad"]:
                self.assertEqual(cli.execute("logs", ["-n", count]).exit_code, 2)

    def test_tail_handles_missing_files_empty_files_and_count_limits(self):
        path = self.root / "example.log"
        self.assertEqual(read_log_tail(path), [])
        path.write_text("", encoding="utf-8")
        self.assertEqual(read_log_tail(path), [])
        path.write_text("one\ntwo\nthree\n", encoding="utf-8")
        self.assertEqual(read_log_tail(path, 2), ["two", "three"])
        with self.assertRaises(ValueError):
            read_log_tail(path, 1001)

    def test_configuration_supports_logging_settings_and_rejects_invalid_values(self):
        path = self.root / "settings.toml"
        path.write_text('[logging]\nlevel="debug"\nconsole_level="warning"\n'
                        'max_bytes=5000\nbackup_count=4\n', encoding="utf-8")
        config = load_config(path, environ={})
        self.assertEqual((config.log_level, config.log_console_level), ("DEBUG", "WARNING"))
        self.assertEqual((config.log_max_bytes, config.log_backup_count), (5000, 4))
        for settings in [{"log_console_level": "LOUD"}, {"log_max_bytes": 0},
                         {"log_backup_count": 0}, {"log_backup_count": True}]:
            with self.subTest(settings=settings):
                with self.assertRaises(ConfigurationError):
                    replace(self.config, **settings)

    def test_direct_and_piped_output_keep_logs_on_stderr(self):
        path = self.root / "settings.toml"
        path.write_text('[paths]\ndata_dir="runtime"\n', encoding="utf-8")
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
