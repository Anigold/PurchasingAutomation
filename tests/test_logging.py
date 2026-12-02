from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import textwrap

from purchasing_automation.logging import get_logger, read_log_tail
from tests.logging_helpers import LoggingTestCase


class LoggingTests(LoggingTestCase):
    def test_default_logging_writes_diagnostics_and_tracebacks_only_to_the_file(self):
        messages = []
        with self.manager(level="DEBUG", console_level="DEBUG") as manager, manager.subscribe(messages.append):
            logger = manager.get_logger("craftable")
            logger.debug("Browser diagnostics")
            try:
                raise RuntimeError("Order table missing")
            except RuntimeError:
                logger.exception("Could not read current orders")
            manager.flush()
            self.assertFalse(manager.status()["Console enabled"])
        self.assertEqual(messages, [])
        self.assertIn("Browser diagnostics", self.text())
        self.assertIn("RuntimeError: Order table missing", self.text())
        self.assertIn("Logging stopped", self.text())

    def test_headless_logging_runs_with_cli_and_terminal_imports_blocked(self):
        script = textwrap.dedent('''
            import importlib.abc
            import sys
            from pathlib import Path

            blocked = ("purchasing_automation.cli", "purchasing_automation.config",
                       "purchasing_automation.application", "prompt_toolkit")
            class DenyUI(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    if any(fullname == prefix or fullname.startswith(prefix + ".") for prefix in blocked):
                        raise ImportError("Headless logging imported " + fullname)
            sys.meta_path.insert(0, DenyUI())
            from purchasing_automation.logging import LoggingConfig, LogManager, get_logger
            from purchasing_automation.logging_setup import get_logger as compatible_get_logger
            assert compatible_get_logger is get_logger
            with LogManager(LoggingConfig(file=Path(sys.argv[1]))) as service:
                get_logger("scheduled_job").info("Headless job completed")
                assert service.status()["Active"] is True
            assert "Headless job completed" in Path(sys.argv[1]).read_text()
            assert not any(name == prefix or name.startswith(prefix + ".")
                           for name in sys.modules for prefix in blocked)
        ''')
        result = subprocess.run([sys.executable, "-c", script, str(self.config.file)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_constructing_manager_and_named_logger_does_not_write_files(self):
        manager = self.manager()
        self.assertIs(manager.get_logger("vendor"), get_logger("purchasing_automation.vendor"))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_child_loggers_have_independent_console_and_file_thresholds(self):
        manager = self.manager(level="DEBUG", console_level="WARNING", console_enabled=True)
        messages = []
        with manager, manager.subscribe(messages.append):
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
        manager = self.manager(level="ERROR", console_level="DEBUG", console_enabled=True)
        messages = []
        with manager, manager.subscribe(messages.append):
            manager.get_logger("orders").debug("Console diagnostics")
            manager.get_logger("orders").error("Failed to connect")
            manager.flush()
            self.assertNotIn("Console diagnostics", self.text())
            self.assertIn("Failed to connect", self.text())
            self.assertTrue(any("Console diagnostics" in message for message in messages))

    def test_traceback_is_in_the_file_but_not_the_console(self):
        manager = self.manager(console_enabled=True)
        messages = []
        with manager, manager.subscribe(messages.append):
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
        manager = self.manager(max_bytes=700, backup_count=2)
        with manager:
            for index in range(30):
                manager.get_logger("orders").info("record-%02d %s", index, "x" * 100)
            manager.flush()
            self.assertIn("record-29", self.text())
        files = sorted(path.name for path in self.config.file.parent.iterdir())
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
        manager = self.manager(console_enabled=True)
        messages = []

        def disconnected(message):
            raise RuntimeError("Display closed")

        with manager:
            with manager.subscribe(messages.append), manager.subscribe(disconnected):
                get_logger("orders").info("Visible")
            get_logger("orders").info("File only")
            manager.flush()
        self.assertEqual(len(messages), 1)
        self.assertIn("Visible", messages[0])
        self.assertIn("File only", self.text())

    def test_worker_threads_write_complete_records(self):
        with self.manager(max_bytes=1_000_000) as manager:
            logger = manager.get_logger("worker")
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda number: logger.info("worker-record-%03d", number), range(80)))
            manager.flush()
            lines = self.text().splitlines()
            for number in range(80):
                self.assertEqual(sum(f"worker-record-{number:03d}" in line for line in lines), 1)

    def test_tail_handles_missing_files_empty_files_and_count_limits(self):
        path = self.root / "example.log"
        self.assertEqual(read_log_tail(path), [])
        path.write_text("", encoding="utf-8")
        self.assertEqual(read_log_tail(path), [])
        path.write_text("one\ntwo\nthree\n", encoding="utf-8")
        self.assertEqual(read_log_tail(path, 2), ["two", "three"])
        with self.assertRaises(ValueError):
            read_log_tail(path, 1001)
