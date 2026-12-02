from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from purchasing_automation.application import create_cli
from purchasing_automation.config import CLIConfig


class CLITestCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = CLIConfig(data_dir=self.root, history_enabled=False)
        self.cli = create_cli(self.config)
        self.addCleanup(self.cli.close)
