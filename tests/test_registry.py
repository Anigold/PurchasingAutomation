import importlib
import sys
import textwrap
import uuid

from purchasing_automation.cli.registry import CommandRegistrationError

from tests.helpers import CLITestCase


class DiscoveryTests(CLITestCase):
    def package(self, files):
        name = "cli_test_" + uuid.uuid4().hex
        root = self.root / name
        root.mkdir()
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(textwrap.dedent(content), encoding="utf-8")
        sys.path.insert(0, str(self.root))
        importlib.invalidate_caches()

        def cleanup():
            sys.path.remove(str(self.root))
            for module in list(sys.modules):
                if module == name or module.startswith(name + "."):
                    del sys.modules[module]

        self.addCleanup(cleanup)
        return name

    def test_nested_commands_are_discovered_and_reexports_are_ignored(self):
        package = self.package({
            "__init__.py": "from .nested.command import Example\n",
            "nested/__init__.py": "",
            "nested/command.py": '''
                from purchasing_automation.cli import Command, CommandResult
                class Example(Command):
                    name = "example"
                    def command(self, args):
                        return CommandResult.text("Discovered")
                AnotherExport = Example
            ''',
        })
        self.assertEqual(self.cli.load_commands_from_package(package), 1)
        self.assertEqual(self.cli.execute("example").payload, "Discovered")

    def test_failed_batch_does_not_partially_register_commands(self):
        package = self.package({
            "__init__.py": "",
            "a_good.py": '''
                from purchasing_automation.cli import Command
                class Good(Command):
                    name = "new-command"
                    def command(self, args): pass
            ''',
            "z_conflict.py": '''
                from purchasing_automation.cli import Command
                class Conflict(Command):
                    name = "about"
                    def command(self, args): pass
            ''',
        })
        with self.assertRaisesRegex(CommandRegistrationError, "about"):
            self.cli.load_commands_from_package(package)
        self.assertNotIn("new-command", self.cli.commands)

    def test_bad_import_identifies_the_package_and_preserves_existing_commands(self):
        package = self.package({"__init__.py": "", "broken.py": "raise RuntimeError('Broken import')"})
        with self.assertRaisesRegex(CommandRegistrationError, package):
            self.cli.load_commands_from_package(package)
        self.assertEqual(self.cli.execute("about").exit_code, 0)
