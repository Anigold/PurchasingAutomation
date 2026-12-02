import argparse
import io
import subprocess
import sys
import textwrap
from contextlib import redirect_stderr

from purchasing_automation.cli import CLI, Command, CommandResult
from purchasing_automation.cli.registry import CommandRegistrationError
from purchasing_automation.cli.rendering import ResultRenderer

from tests.helpers import CLITestCase


class CLIExecutionTests(CLITestCase):
    def test_cli_runs_with_application_and_custom_logging_imports_blocked(self):
        script = textwrap.dedent('''
            import importlib.abc
            import sys
            from pathlib import Path

            blocked = ("purchasing_automation.logging", "purchasing_automation.logging_setup",
                       "purchasing_automation.config", "purchasing_automation.application")
            class DenyApplication(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    if any(fullname == prefix or fullname.startswith(prefix + ".") for prefix in blocked):
                        raise ImportError("Independent CLI imported " + fullname)
            sys.meta_path.insert(0, DenyApplication())
            from purchasing_automation.cli import CLI, CLIConfig
            with CLI(CLIConfig(history_file=Path(sys.argv[1]), history_enabled=False)) as cli:
                assert cli.execute("about").exit_code == 0
                assert cli.execute("help").exit_code == 0
                assert "logs" not in cli.commands
            assert not Path(sys.argv[1]).exists()
        ''')
        result = subprocess.run([sys.executable, "-c", script, str(self.root / "history")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_and_invalid_arguments_leave_session_usable(self):
        for line, status in [("about --help", 0), ("about --unknown", 2), ("unknown", 2),
                             ('help "unterminated', 2)]:
            with self.subTest(line=line):
                result = self.cli.handle_command(line)
                self.assertEqual(result.exit_code, status)
                self.assertFalse(self.cli.closed)
                self.assertFalse(self.cli.exit_requested)
                self.assertEqual(self.cli.handle_command("about").exit_code, 0)

    def test_blank_command_is_a_noop(self):
        self.assertEqual(self.cli.handle_command(" \t ").kind, "empty")

    def test_quoted_arguments_reach_the_service_intact(self):
        received = []

        class Download(Command):
            name = "download"

            def arguments(self):
                parser = super().arguments()
                parser.add_argument("--vendor", required=True)
                return parser

            def command(self, args):
                vendor = self.arguments().parse_args(args).vendor
                self.context.service("download")(vendor)
                return CommandResult.text("Downloaded.")

        with CLI(self.config, services={"download": received.append}) as cli:
            cli.register_command(Download)
            result = cli.handle_command('download --vendor "Hill & Markes"')
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(received, ["Hill & Markes"])

    def test_service_failures_are_reported_and_next_command_still_runs(self):
        class Failing(Command):
            name = "failing"

            def command(self, args):
                raise RuntimeError("Service is unavailable")

        self.cli.register_command(Failing)
        result = self.cli.execute("failing")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("Service is unavailable", result.payload)
        self.assertEqual(self.cli.execute("about").exit_code, 0)

    def test_plain_argparse_systemexit_cannot_kill_the_session(self):
        class Legacy(Command):
            name = "legacy"

            def command(self, args):
                argparse.ArgumentParser(prog=self.name).parse_args(args)

        self.cli.register_command(Legacy)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.cli.execute("legacy", ["--bad"]).exit_code, 2)
        self.assertEqual(self.cli.execute("about").exit_code, 0)

    def test_unstructured_results_are_rejected(self):
        class Invalid(Command):
            name = "invalid"

            def command(self, args):
                return "Please return a structured result"

        self.cli.register_command(Invalid)
        self.assertEqual(self.cli.execute("invalid").exit_code, 1)

    def test_help_lists_each_command_once_and_supports_aliases(self):
        result = self.cli.execute("help")
        names = [row[0] for row in result.payload.rows]
        self.assertEqual(names, ["about", "clear", "db", "exit", "help", "logs", "sync"])
        alias_help = ResultRenderer().plain_text(self.cli.execute("help", ["quit"]))
        self.assertIn("usage: exit", alias_help)
        self.assertEqual(self.cli.execute("help", ["missing"]).exit_code, 2)

    def test_alias_requests_clean_shutdown(self):
        result = self.cli.execute("quit")
        self.assertTrue(result.exit_requested)
        self.assertTrue(self.cli.exit_requested)

    def test_duplicate_alias_is_rejected_without_overwriting_existing_command(self):
        original = self.cli.commands["about"]

        class Conflicting(Command):
            name = "unique"
            aliases = ("about",)

            def command(self, args):
                return CommandResult()

        with self.assertRaises(CommandRegistrationError):
            self.cli.register_command(Conflicting)
        self.assertIs(self.cli.commands["about"], original)
        self.assertNotIn("unique", self.cli.commands)

    def test_cleanup_runs_in_reverse_order_once_even_when_one_callback_fails(self):
        calls = []

        def failing():
            calls.append("second")
            raise RuntimeError("Cleanup failed")

        self.cli.register_cleanup(lambda: calls.append("first"))
        self.cli.register_cleanup(failing)
        self.cli.register_cleanup(lambda: calls.append("third"))
        self.cli.close()
        self.cli.close()
        self.assertEqual(calls, ["third", "second", "first"])
        self.assertEqual(len(self.cli.cleanup_errors), 1)
        self.assertEqual(self.cli.execute("about").exit_code, 1)

    def test_context_manager_cleans_up_after_an_exception(self):
        calls = []
        with self.assertRaises(RuntimeError):
            with CLI(self.config) as cli:
                cli.register_cleanup(lambda: calls.append("closed"))
                raise RuntimeError("Caller failed")
        self.assertEqual(calls, ["closed"])

    def test_constructing_cli_creates_no_history_or_data_files(self):
        self.assertEqual(list(self.root.iterdir()), [])
