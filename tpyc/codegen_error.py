"""The error a compile raises when a construct has no C++ spelling.

In a module of its own so the type system and the template expansion can
raise it without importing a printer.
"""

from __future__ import annotations

from typing import Protocol


class _SourceLine(Protocol):
    """The part of a `parse.SourceLocation` the message prints: this layer
    does not import the parser."""
    line: int

    def note(self) -> str: ...


class CodeGenError(Exception):
    """Error during C++ code generation."""
    def __init__(self, message: str, loc: _SourceLine | None = None,
                 filename: str | None = None, module: str | None = None):
        self.message = message
        self.loc = loc
        self.filename = filename
        self.module = module
        super().__init__(message)

    def format(self, filename: str = "<unknown>") -> str:
        """Format error with file:line prefix."""
        name = self.filename or filename
        if self.loc:
            return (f"{name}:{self.loc.line}: error: {self.message}"
                    f"{self.loc.note()}")
        return f"{name}: error: {self.message}"
