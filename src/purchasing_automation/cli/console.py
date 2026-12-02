"""Optional console-message input, independent of the source of those messages."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol


class ConsoleMessageSource(Protocol):
    def subscribe(self, listener: Callable[[str], None]) -> AbstractContextManager[None]:
        """Deliver messages for this scope; the caller may use another thread."""
        ...
