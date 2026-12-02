import io
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from purchasing_automation.__main__ import main

from tests.helpers import CLITestCase


class EntrypointTests(CLITestCase):
    def setUp(self):
        super().setUp()
        self.path = self.root / "settings.toml"
        self.path.write_text('[paths]\ndata_dir="runtime"\n', encoding="utf-8")

    def test_direct_execution_preserves_spaces_in_argv_values(self):
        # A command argument stays a single token; it is not joined and re-parsed.
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(["--config", str(self.path), "help", "not a command"])
        self.assertEqual(status, 2)
        self.assertIn("'not a command'", stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")

    def test_command_help_and_errors_have_meaningful_exit_status(self):
        for command, status in [(["about"], 0), (["about", "--help"], 0),
                                (["about", "--bad"], 2), (["missing"], 2)]:
            with self.subTest(command=command):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(main(["--config", str(self.path), *command]), status)

    def test_piped_commands_use_plain_output_and_exit_stops_the_loop(self):
        stdout = io.StringIO()
        with patch("sys.stdin", io.StringIO("about --bad\nabout\nexit\nunknown\n")):
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--config", str(self.path)]), 0)
        self.assertIn("Application", stdout.getvalue())
        self.assertNotIn("Unknown command", stdout.getvalue())
        self.assertNotIn("\x1b", stdout.getvalue())

    def test_explicit_configuration_error_is_reported_without_traceback(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            status = main(["--config", str(self.root / "missing.toml"), "about"])
        self.assertEqual(status, 2)
        self.assertIn("Could not load configuration", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())
