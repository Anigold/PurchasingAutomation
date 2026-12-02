"""Terminal presentation. The command engine remains usable without this UI."""

from __future__ import annotations

import asyncio
import sys
from contextlib import nullcontext
from typing import TYPE_CHECKING, TextIO

from prompt_toolkit import Application, PromptSession
from prompt_toolkit.completion import ThreadedCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, has_focus
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.input import Input
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Float, FloatContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.containers import ConditionalContainer
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.output import Output
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.shortcuts import clear
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Frame, TextArea

from .completion import CLICompleter
from .console import ConsoleMessageSource
from .rendering import ResultRenderer
from .result import CommandResult

if TYPE_CHECKING:
    from .cli import CLI


def _history(cli: CLI) -> History:
    if not cli.config.history_enabled:
        return InMemoryHistory()
    cli.config.history_file.parent.mkdir(parents=True, exist_ok=True)
    return FileHistory(str(cli.config.history_file))


def write_result(result: CommandResult, *, stdout: TextIO | None = None,
                 stderr: TextIO | None = None) -> None:
    text = ResultRenderer().plain_text(result)
    if text:
        stream = (stderr or sys.stderr) if result.exit_code else (stdout or sys.stdout)
        print(text, file=stream, flush=True)


class TerminalUI:
    """Console/details panes with one background command running at a time.

    Ctrl-Q during an automation waits for it to finish before resource cleanup.
    Python cannot safely force-cancel a synchronous browser operation in a thread.
    """

    def __init__(self, cli: CLI, *, input: Input | None = None, output: Output | None = None,
                 welcome_screen: str | None = None,
                 console_messages: ConsoleMessageSource | None = None) -> None:
        self.cli = cli
        self.console_messages = console_messages
        self.renderer = ResultRenderer()
        self.busy = False
        self.quit_requested = False
        self._command_task: asyncio.Task[None] | None = None
        self._last_status = 0
        self.console = TextArea(read_only=True, scrollbar=True, wrap_lines=True)
        self.details = TextArea(read_only=True, scrollbar=True, wrap_lines=False)
        self.command_field = TextArea(
            height=1, multiline=False, prompt=cli.config.prompt,
            read_only=Condition(lambda: self.busy),
            completer=ThreadedCompleter(CLICompleter(cli)), history=_history(cli),
            complete_while_typing=True,
        )
        self.details_frame = Frame(self.details, title="Details (F7)", width=Dimension(weight=2))
        # On narrow terminals, keep the console and command field usable.
        self._show_details = Condition(lambda: self.application.output.get_size().columns >= 80)
        body = HSplit([
            VSplit([Frame(self.console, title="Console (F6)", width=Dimension(weight=1)),
                    ConditionalContainer(self.details_frame, filter=self._show_details)], padding=1),
            Frame(self.command_field, title="Command (F8)"),
            Window(FormattedTextControl(self._footer), height=1, style="class:footer"),
        ])
        root = FloatContainer(body, floats=[
            Float(xcursor=True, ycursor=True, content=CompletionsMenu(max_height=12))
        ])
        self.application: Application[int] = Application(
            layout=Layout(root, focused_element=self.command_field),
            key_bindings=self._keybindings(), full_screen=True,
            mouse_support=cli.config.mouse_support, input=input, output=output,
            style=Style.from_dict({"frame.label": "bold", "footer": "reverse"}),
        )
        self.append_console(welcome_screen if welcome_screen is not None else
                            f"{cli.config.title}\nType 'help' to see available commands.")

    def _footer(self) -> str:
        if self.quit_requested:
            return " Closing after the current command finishes... "
        if self.busy:
            return " Running command | F6 Console | F7 Details | Ctrl-Q Exit when finished "
        return " F6 Console | F7 Details | F8 Command | Ctrl-L Clear | Ctrl-Q Exit "

    def _keybindings(self) -> KeyBindings:
        bindings = KeyBindings()

        @bindings.add("enter", filter=has_focus(self.command_field))
        def submit(event) -> None:
            if self.busy:
                return
            raw = self.command_field.text.strip()
            if not raw:
                return
            self.command_field.buffer.append_to_history()
            self.command_field.buffer.reset()
            self.append_console(f"> {raw}")
            self.busy = True
            self._command_task = asyncio.create_task(self._execute(raw))

        @bindings.add("c-q")
        @bindings.add("c-d", filter=has_focus(self.command_field))
        def exit_cli(event) -> None:
            if self.busy:
                self.quit_requested = True
                event.app.invalidate()
            else:
                event.app.exit(result=self._last_status)

        @bindings.add("c-c")
        def clear_input(event) -> None:
            if not self.busy:
                self.command_field.buffer.reset()
                event.app.layout.focus(self.command_field)

        @bindings.add("c-l")
        def clear_console(event) -> None:
            self.console.text = ""

        @bindings.add("f6")
        def focus_console(event) -> None:
            event.app.layout.focus(self.console)

        @bindings.add("f7")
        def focus_details(event) -> None:
            if self._show_details():
                event.app.layout.focus(self.details)

        @bindings.add("f8")
        def focus_command(event) -> None:
            event.app.layout.focus(self.command_field)

        return bindings

    async def _execute(self, raw: str) -> None:
        try:
            result = await asyncio.to_thread(self.cli.handle_command, raw)
            self._last_status = result.exit_code
            self.display(result)
        except Exception as exc:
            self.cli.logger.exception("Could not display command result")
            self._last_status = 1
            self.append_console(f"Error displaying result: {exc}")
        finally:
            self.busy = False
            if (self.quit_requested or self.cli.exit_requested) and self.application.is_running:
                self.application.exit(result=self._last_status)
            self.application.invalidate()

    def display(self, result: CommandResult) -> None:
        if result.clear_target in {"console", "both"}:
            self.console.text = ""
        if result.clear_target in {"side", "both"}:
            self.details.text = ""
            self.details_frame.title = "Details (F7)"
        plan = self.renderer.render(result)
        self.append_console(plan.console)
        if plan.details is not None:
            self.details_frame.title = plan.title
            self.details.text = (plan.details if plan.replace_details
                                 else "\n".join(filter(None, [self.details.text, plan.details])))
            if not self._show_details():
                self.append_console(plan.details)

    def append_console(self, text: str) -> None:
        if not text:
            return
        combined = "\n".join(filter(None, [self.console.text.rstrip("\n"), text]))
        combined = "\n".join(combined.splitlines()[-self.cli.config.max_console_lines:]) + "\n"
        self.console.buffer.set_document(Document(combined, len(combined)), bypass_readonly=True)

    async def run_async(self) -> int:
        loop = asyncio.get_running_loop()

        def post_log(message: str) -> None:
            loop.call_soon_threadsafe(self.append_console, message)

        subscription = (self.console_messages.subscribe(post_log)
                        if self.console_messages is not None else nullcontext())
        with subscription:
            try:
                return await self.application.run_async()
            finally:
                # A failed terminal/EOF must not close services while a worker uses them.
                if self._command_task is not None:
                    await asyncio.shield(self._command_task)

    def run(self) -> int:
        return asyncio.run(self.run_async())


def run_plain(cli: CLI, *, welcome_screen: str | None = None,
              console_messages: ConsoleMessageSource | None = None) -> int:
    """A normal prompt for --plain, or a prompt-free loop when input is piped."""
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    session = (PromptSession(history=_history(cli), completer=ThreadedCompleter(CLICompleter(cli)))
               if interactive else None)
    if interactive:
        print(welcome_screen or f"{cli.config.title}\nType 'help' to see available commands.")
    subscription = (console_messages.subscribe(lambda message: print(message, file=sys.stderr, flush=True))
                    if console_messages is not None else nullcontext())
    # Keep messages from service threads above the normal prompt as well.
    with subscription, (patch_stdout(raw=True) if interactive else nullcontext()):
        return _run_plain_loop(cli, session, interactive)


def _run_plain_loop(cli: CLI, session: PromptSession | None, interactive: bool) -> int:
    status = 0
    while not cli.exit_requested:
        try:
            if session is not None:
                raw = session.prompt(cli.config.prompt)
            else:
                raw = sys.stdin.readline()
                if not raw:
                    break
        except EOFError:
            break
        except KeyboardInterrupt:
            if interactive:
                continue
            return 130
        result = cli.handle_command(raw)
        status = result.exit_code
        if interactive and result.clear_target in {"console", "both"}:
            clear()
        write_result(result)
    return status


def run_interactive(cli: CLI, *, welcome_screen: str | None = None, plain: bool = False,
                    console_messages: ConsoleMessageSource | None = None) -> int:
    if plain or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return run_plain(cli, welcome_screen=welcome_screen, console_messages=console_messages)
    return TerminalUI(cli, welcome_screen=welcome_screen, console_messages=console_messages).run()
