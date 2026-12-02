import asyncio
import threading
from dataclasses import replace
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.history import FileHistory
from prompt_toolkit.output import DummyOutput

from purchasing_automation.application import create_cli
from purchasing_automation.cli import Command, CommandResult
from purchasing_automation.cli.terminal import TerminalUI
from purchasing_automation.cli.config import CLIConfig
from purchasing_automation.logging import LoggingConfig, LogManager


async def eventually(predicate, timeout=3):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


class TerminalTests(IsolatedAsyncioTestCase):
    async def test_console_accepts_messages_from_a_non_logging_service(self):
        class Notifications:
            listener = None

            @contextmanager
            def subscribe(self, listener):
                self.listener = listener
                try:
                    yield
                finally:
                    self.listener = None

        source = Notifications()
        with create_pipe_input() as pipe:
            ui = TerminalUI(self.cli, input=pipe, output=DummyOutput(), console_messages=source)
            running = asyncio.create_task(ui.run_async())
            try:
                await eventually(lambda: ui.application.is_running)
                source.listener("External service notification")
                await eventually(lambda: "External service notification" in ui.console.text)
                pipe.send_text("exit\r")
                await asyncio.wait_for(running, 3)
                self.assertIsNone(source.listener)
            finally:
                if not running.done():
                    ui.application.exit()
                    await running

    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = CLIConfig(history_file=Path(directory.name) / "history", history_enabled=False)
        self.cli = create_cli(self.config)
        self.addCleanup(self.cli.close)

    async def test_real_input_survives_bad_arguments_displays_results_and_exits(self):
        with create_pipe_input() as pipe:
            ui = TerminalUI(self.cli, input=pipe, output=DummyOutput())
            running = asyncio.create_task(ui.run_async())
            try:
                await eventually(lambda: ui.application.is_running)
                pipe.send_text("about --bad\r")
                await eventually(lambda: "unrecognized arguments" in ui.console.text)
                pipe.send_text("about\r")
                await eventually(lambda: "Application" in ui.details.text)
                self.assertIn("0.1.0", ui.details.text)
                pipe.send_text("exit\r")
                self.assertEqual(await asyncio.wait_for(running, 3), 0)
            finally:
                if not running.done():
                    ui.application.exit()
                    await running

    async def test_quit_waits_for_worker_before_resources_are_closed(self):
        started, finish = threading.Event(), threading.Event()
        calls = []

        class Slow(Command):
            name = "slow"

            def command(self, args):
                started.set()
                if not finish.wait(5):
                    raise RuntimeError("Test worker timed out")
                calls.append("finished")
                return CommandResult.text("Finished")

        self.cli.register_command(Slow)
        self.cli.register_cleanup(lambda: calls.append("closed"))
        with create_pipe_input() as pipe:
            ui = TerminalUI(self.cli, input=pipe, output=DummyOutput())
            running = asyncio.create_task(ui.run_async())
            try:
                await eventually(lambda: ui.application.is_running)
                pipe.send_text("slow\r")
                await eventually(started.is_set)
                pipe.send_text("\x11")  # Ctrl-Q is handled while the worker is blocked.
                await eventually(lambda: ui.quit_requested)
                self.assertFalse(running.done())
                self.assertEqual(calls, [])
                finish.set()
                self.assertEqual(await asyncio.wait_for(running, 3), 0)
                self.cli.close()
                self.assertEqual(calls, ["finished", "closed"])
            finally:
                finish.set()
                if not running.done():
                    ui.application.exit()
                    await running

    async def test_history_persists_each_submitted_command_once(self):
        config = replace(self.config, history_enabled=True)
        with create_cli(config) as cli, create_pipe_input() as pipe:
            ui = TerminalUI(cli, input=pipe, output=DummyOutput())
            running = asyncio.create_task(ui.run_async())
            try:
                await eventually(lambda: ui.application.is_running)
                pipe.send_text("about\r")
                await eventually(lambda: "Application" in ui.details.text)
                pipe.send_text("exit\r")
                await asyncio.wait_for(running, 3)
                history = list(FileHistory(str(config.history_file)).load_history_strings())
                self.assertEqual(history, ["exit", "about"])
            finally:
                if not running.done():
                    ui.application.exit()
                    await running

    async def test_worker_logs_are_displayed_live_on_the_ui_thread(self):
        finish = threading.Event()
        ui_thread = threading.get_ident()

        class Progress(Command):
            name = "progress"

            def command(self, args):
                self.context.logger.info("Downloading vendor orders")
                if not finish.wait(5):
                    raise RuntimeError("Test worker timed out")
                return CommandResult.text("Download complete")

        logging_config = LoggingConfig(file=self.config.history_file.parent / "logs/purchasing.log",
                                       console_enabled=True)
        with LogManager(logging_config) as manager:
            with create_cli(self.config, services={"logging": manager}) as cli, create_pipe_input() as pipe:
                cli.register_command(Progress)
                ui = TerminalUI(cli, input=pipe, output=DummyOutput(), console_messages=manager)
                append = ui.append_console
                write_threads = []

                def record_append(message):
                    write_threads.append(threading.get_ident())
                    append(message)

                ui.append_console = record_append
                running = asyncio.create_task(ui.run_async())
                try:
                    await eventually(lambda: ui.application.is_running)
                    pipe.send_text("progress\r")
                    await eventually(lambda: "Downloading vendor orders" in ui.console.text)
                    self.assertTrue(ui.busy)
                    self.assertEqual(set(write_threads), {ui_thread})
                    finish.set()
                    await eventually(lambda: "Download complete" in ui.console.text)
                    pipe.send_text("exit\r")
                    await asyncio.wait_for(running, 3)
                    manager.get_logger("orders").info("After the terminal closed")
                    await asyncio.sleep(0)
                    self.assertNotIn("After the terminal closed", ui.console.text)
                finally:
                    finish.set()
                    if not running.done():
                        ui.application.exit()
                        await running

    async def test_clear_and_empty_output_remove_previous_panel_content(self):
        with create_pipe_input() as pipe:
            ui = TerminalUI(self.cli, input=pipe, output=DummyOutput())
            ui.display(CommandResult.text("Old details", target="side"))
            ui.display(CommandResult.text("", target="side"))
            self.assertEqual(ui.details.text, "")
            ui.display(CommandResult.text("More details", target="side"))
            ui.display(self.cli.handle_command("clear both"))
            self.assertEqual(ui.details.text, "")
            self.assertEqual(ui.console.text, "")
