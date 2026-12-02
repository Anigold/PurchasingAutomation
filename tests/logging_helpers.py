from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from purchasing_automation.logging import LoggingConfig, LogManager


class LoggingTestCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = LoggingConfig(file=self.root / "logs/purchasing.log")

    def manager(self, **settings):
        manager = LogManager(replace(self.config, **settings))
        self.addCleanup(manager.close)
        return manager

    def text(self):
        return self.config.file.read_text(encoding="utf-8")
