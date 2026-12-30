"""Why a part of a program has no THIR. Neither is ever answered by a default
or a second try."""

from __future__ import annotations


class Unlowered(Exception):
    """`line`: where in its source file, None where it has no line."""
    line: int | None


class NotSupported(Unlowered):
    """The program uses something THIR cannot say yet. `what` is for the user."""

    def __init__(self, line: int | None, what: str) -> None:
        super().__init__(f"{what} is not supported yet")
        self.line, self.what = line, what


class UsesNotSupported(NotSupported):
    """Nothing is wrong with a declaration itself, but with one that it names."""


class Invalid(Unlowered):
    """Python has no meaning for this either, but the analysis let it pass."""

    def __init__(self, line: int | None, text: str) -> None:
        super().__init__(text)
        self.line = line


class MissingFact(Unlowered):
    """The compiler decided nothing where a decision is needed. `provider`: who
    has to."""

    def __init__(self, line: int | None, fact: str, provider: str) -> None:
        super().__init__(f"internal: no {fact} (from {provider})")
        self.line, self.fact, self.provider = line, fact, provider
