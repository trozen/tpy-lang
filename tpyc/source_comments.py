"""The Python that stands above the generated C++ as comments: a whole definition
above its C++, only its signature above the declaration in the header, and the
statements of the module above the function that runs them."""

from __future__ import annotations

import io
import tokenize
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .parse.nodes import SourceLocation


@dataclass(frozen=True)
class SourceText:
    """The source of one module. What a method returns are lines of text, with
    their numbers in front if `numbers`; lines are counted from 1."""
    lines: Sequence[str]
    numbers: bool

    def definition(self, loc: SourceLocation | None) -> list[str]:
        """With the decorators and the comments directly above it."""
        if not self._has(loc):
            return []
        decorators = self._above(loc.line, "@")
        comments = self._above(decorators[0] if decorators else loc.line, "#")
        return self._text([*comments, *decorators, *self._all(loc)])

    def signature(self, loc: SourceLocation | None) -> list[str]:
        """With the decorators."""
        if not self._has(loc):
            return []
        return self._text([*self._above(loc.line, "@"),
                           *range(loc.line, self._logical_end(loc.line) + 1)])

    def statements(self, locs: Iterable[SourceLocation | None]) -> list[str]:
        """Each with the comments directly above it; an empty line stands for
        whatever was left out between two."""
        out: list[str] = []
        last = 0
        for loc in locs:
            if not self._has(loc) or loc.line <= last:
                continue
            taken = [n for n in (*self._above(loc.line, "#"), *self._all(loc)) if n > last]
            if last and taken[0] > last + 1:
                out.append("")
            out += self._text(taken)
            last = taken[-1]
        return out

    def _has(self, loc: SourceLocation | None) -> bool:
        return loc is not None and 0 < loc.line <= len(self.lines)

    def _all(self, loc: SourceLocation) -> range:
        end = loc.end_line if loc.end_line is not None else self._logical_end(loc.line)
        return range(loc.line, min(end, len(self.lines)) + 1)

    def _above(self, line: int, mark: str) -> list[int]:
        """The lines directly above that start with `mark`, as far in as `line`: a
        comment further in belongs to the definition before."""
        indent, first = _indent(self.lines[line - 1]), line
        while first > 1:
            above = self.lines[first - 2]
            if not above.lstrip().startswith(mark) or _indent(above) != indent:
                break
            first -= 1
        return list(range(first, line))

    def _logical_end(self, line: int) -> int:
        """Where what starts at a line ends when brackets go on over several."""
        rest = io.StringIO("\n".join(self.lines[line - 1:]) + "\n")
        try:
            for token in tokenize.generate_tokens(rest.readline):
                if token.type == tokenize.NEWLINE:
                    return line + token.start[0] - 1
        except (tokenize.TokenError, IndentationError):
            # The language of a frontend plugin.
            pass
        return line

    def _text(self, taken: Sequence[int]) -> list[str]:
        """Moved to the left as one block, so that it keeps its shape."""
        lines = [self.lines[n - 1].rstrip() for n in taken]
        indent = min((_indent(x) for x in lines if x), default=0)
        return [f"{n}: {x[indent:]}".rstrip() if self.numbers else x[indent:]
                for n, x in zip(taken, lines)]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())
