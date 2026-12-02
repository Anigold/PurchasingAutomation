from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from purchasing_automation.config import ConfigurationError, load_config


class ConfigurationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_default_settings_need_no_configuration_file(self):
        config = load_config(cwd=self.root, environ={})
        self.assertEqual(config.cli.prompt, "Purchasing> ")
        self.assertEqual(config.cli.history_file, config.data_dir / "history")
        self.assertFalse(list(self.root.iterdir()))

    def test_paths_resolve_against_the_configuration_file(self):
        folder = self.root / "settings"
        folder.mkdir()
        path = folder / "custom.toml"
        path.write_text('[paths]\ndata_dir="../runtime"\nhistory_file="history"\n', encoding="utf-8")
        config = load_config(path, environ={}, cwd=self.root)
        self.assertEqual(config.data_dir, self.root / "runtime")
        self.assertEqual(config.cli.history_file, folder / "history")
        self.assertEqual(config.logging.file, self.root / "runtime/logs/purchasing.log")

    def test_explicit_file_overrides_environment_and_local_default(self):
        self.write("purchasing.toml", '[cli]\ntitle="Local"\n')
        environment = self.write("environment.toml", '[cli]\ntitle="Environment"\n')
        explicit = self.write("explicit.toml", '[cli]\ntitle="Explicit"\n')
        env = {"PURCHASING_CONFIG": str(environment)}
        self.assertEqual(load_config(cwd=self.root, environ={}).cli.title, "Local")
        self.assertEqual(load_config(cwd=self.root, environ=env).cli.title, "Environment")
        self.assertEqual(load_config(explicit, cwd=self.root, environ=env).cli.title, "Explicit")

    def test_missing_selected_file_reports_the_path(self):
        with self.assertRaisesRegex(ConfigurationError, "missing.toml"):
            load_config(self.root / "missing.toml", environ={})

    def test_invalid_settings_fail_instead_of_silently_using_defaults(self):
        for text in ['[cli]\nunknown=true', '[cli]\nhistory_enabled="yes"',
                     '[cli]\nmax_console_lines=0', '[paths]\ndata_dir=3',
                     '[logging]\nlevel="LOUD"', '[logging]\nlevel=[]', '[logging]\nconsole_enabled="false"',
                     '[logging]\nconsole_enabled=1', '[other]\nx=1', '[cli']:
            with self.subTest(text=text):
                with self.assertRaises(ConfigurationError):
                    load_config(self.write("invalid.toml", text), environ={})

    def test_user_home_paths_expand(self):
        path = self.write("home.toml", '[paths]\ndata_dir="~/purchasing-test"\n')
        self.assertEqual(load_config(path, environ={}).data_dir, Path.home() / "purchasing-test")
