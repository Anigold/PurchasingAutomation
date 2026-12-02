"""Completion follows command argument definitions and tolerates unfinished quotes."""

from __future__ import annotations

import argparse
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.document import Document

if TYPE_CHECKING:
    from .cli import CLI
    from .command import Command


@dataclass(frozen=True, slots=True)
class CompletionItem:
    value: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class _Token:
    value: str
    start: int


def _tokens(text: str) -> list[_Token]:
    """Track the start of a whole quoted token, including when its quote is still open."""
    result: list[_Token] = []
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        start = index
        value: list[str] = []
        quote: str | None = None
        while index < len(text):
            char = text[index]
            if quote is None and char.isspace():
                break
            if char in {"'", '"'}:
                if quote is None:
                    quote = char
                elif quote == char:
                    quote = None
                else:
                    value.append(char)
            elif char == "\\" and quote != "'" and index + 1 < len(text):
                following = text[index + 1]
                if quote is None or following in {'"', "\\"}:
                    value.append(following)
                    index += 1
                else:
                    value.append(char)
            else:
                value.append(char)
            index += 1
        result.append(_Token("".join(value), start))
    if not result or (index == len(text) and text and text[-1].isspace() and quote is None):
        result.append(_Token("", len(text)))
    return result


class CLICompleter(Completer):
    def __init__(self, cli: CLI) -> None:
        self.cli = cli

    def get_completions(self, document: Document, complete_event: object) -> Iterable[Completion]:
        tokens = _tokens(document.text_before_cursor)
        current = tokens[-1]
        equal_prefix = ""
        if len(tokens) > 1 and current.value.startswith("-") and "=" in current.value:
            equal_prefix = current.value.partition("=")[0] + "="
        for item in self.suggestions(document.text_before_cursor):
            insertion = equal_prefix + item.value if equal_prefix else item.value
            yield Completion(
                text=shlex.quote(insertion),
                start_position=current.start - len(document.text_before_cursor),
                display=item.value,
                display_meta=item.description,
            )

    def suggestions(self, text: str) -> list[CompletionItem]:
        tokens = _tokens(text)
        current = tokens[-1]
        if len(tokens) == 1:
            return self._filter(
                (CompletionItem(name, command.description)
                 for name, command in self.cli.commands.items()), current.value
            )
        command = self.cli.commands.get(tokens[0].value)
        if command is None:
            return []
        try:
            parser = command.arguments()
            # Argparse has no public enumeration API. Keep its introspection here.
            actions = parser._actions
            options = {flag: action for action in actions for flag in action.option_strings}
            used: set[argparse.Action] = set()
            active: argparse.Action | None = None
            values: list[str] = []
            positional_values: list[str] = []
            options_ended = False
            for token in tokens[1:-1]:
                value = token.value
                if value == "--" and not options_ended:
                    options_ended = True
                    active = None
                    continue
                flag, equals, inline_value = value.partition("=")
                if not options_ended and flag in options:
                    active = options[flag]
                    used.add(active)
                    values = [inline_value] if equals else []
                    if self._filled(active, len(values)):
                        active = None
                elif active is not None:
                    values.append(value)
                    if self._filled(active, len(values)):
                        active = None
                else:
                    positional_values.append(value)

            prefix = current.value
            flag, equals, inline_value = prefix.partition("=")
            if not options_ended and equals and flag in options:
                return self._values(command, options[flag], flag, inline_value, [])
            if not options_ended and prefix.startswith("-"):
                return self._filter(
                    (CompletionItem(option, action.help or "") for option, action in options.items()
                     if action not in used and action.help != argparse.SUPPRESS), prefix
                )
            if active is not None:
                flag = next(option for option, action in options.items() if action is active)
                return self._values(command, active, flag, prefix, values)

            positionals = [action for action in actions if not action.option_strings]
            position = self._positional_action(positionals, len(positional_values))
            candidates: list[CompletionItem] = []
            if position is not None:
                candidates.extend(self._values(command, position, "", prefix, positional_values))
            if not options_ended:
                candidates.extend(
                    CompletionItem(option, action.help or "") for option, action in options.items()
                    if action not in used and action.help != argparse.SUPPRESS
                )
            return self._filter(candidates, prefix)
        except Exception:
            self.cli.logger.debug("Completion unavailable for %s", command.name, exc_info=True)
            return []

    @staticmethod
    def _filled(action: argparse.Action, count: int) -> bool:
        nargs = action.nargs
        if nargs in {"+", "*", argparse.REMAINDER}:
            return False
        needed = nargs if isinstance(nargs, int) else 1
        return count >= needed

    @staticmethod
    def _positional_action(actions: list[argparse.Action], count: int) -> argparse.Action | None:
        for action in actions:
            if action.nargs in {"+", "*", argparse.REMAINDER}:
                return action
            needed = action.nargs if isinstance(action.nargs, int) else 1
            if count < needed:
                return action
            count -= needed
        return None

    def _values(self, command: Command, action: argparse.Action, flag: str, prefix: str,
                existing: list[str]) -> list[CompletionItem]:
        candidates: list[CompletionItem] = []
        for entry in command.autocomplete(flag, prefix):
            if isinstance(entry, CompletionItem):
                candidates.append(entry)
            elif isinstance(entry, str):
                candidates.append(CompletionItem(entry))
            elif isinstance(entry, tuple) and len(entry) == 2:
                candidates.append(CompletionItem(str(entry[0]), str(entry[1])))
        if action.choices is not None:
            candidates.extend(CompletionItem(str(choice)) for choice in action.choices)
        return self._filter(candidates, prefix, excluded=existing)

    @staticmethod
    def _filter(items: Iterable[CompletionItem], prefix: str, *,
                excluded: Iterable[str] = ()) -> list[CompletionItem]:
        excluded = set(excluded)
        by_value = {item.value: item for item in items
                    if item.value.casefold().startswith(prefix.casefold()) and item.value not in excluded}
        return sorted(by_value.values(), key=lambda item: item.value.casefold())
