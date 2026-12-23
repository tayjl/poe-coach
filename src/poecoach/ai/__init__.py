"""Optional AI chat: it explains the app's own numbers and never makes them (docs/ai.md).

No Qt. Importing this package loads nothing else, starts nothing and sends nothing.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    """A piece of an answer. `ask` ends with exactly one done, error or cancelled chunk."""

    kind: str  # text | done | error | cancelled
    text: str = ""  # the answer's next piece, or the message to show for an error
    code: str = ""  # error: what went wrong; done: "cut_short" when the model hit its limit


class AiError(Exception):
    """A problem with a message fit to show. It never holds a key, the brief or the question."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
