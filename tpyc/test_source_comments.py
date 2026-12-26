"""Which lines of the source stand above the C++."""

import pytest

from tpyc.parse.nodes import SourceLocation
from tpyc.source_comments import SourceText

_SOURCE = """\
x = 1
# Of the class.
class A:
    # Of the method.
    @one
    @two
    def f(self,
          n):
        return n

        # In the body of f.
    # Not next to g.

    def g(self): return 1
# Of the last.
y = (x +
     1)"""
_TEXT = SourceText(_SOURCE.split("\n"), False)
_F, _G = SourceLocation(7, end_line=9), SourceLocation(14, end_line=14)


def test_a_definition_is_moved_to_the_left_as_a_whole() -> None:
    assert _TEXT.definition(_F) == [
        "# Of the method.", "@one", "@two", "def f(self,", "      n):", "    return n"]
    assert _TEXT.definition(_G) == ["def g(self): return 1"]


def test_a_signature_goes_on_over_brackets() -> None:
    assert _TEXT.signature(_F) == ["@one", "@two", "def f(self,", "      n):"]


def test_a_gap_between_statements_is_one_empty_line() -> None:
    last = SourceLocation(16, end_line=17)
    assert _TEXT.statements([SourceLocation(1, end_line=1), None, last, last]) == [
        "x = 1", "", "# Of the last.", "y = (x +", "     1)"]


def test_lines_have_their_numbers() -> None:
    text = SourceText(["def f():", "", "    pass"], True)
    assert text.definition(SourceLocation(1, end_line=3)) == ["1: def f():", "2:", "3:     pass"]


@pytest.mark.parametrize("loc", [None, SourceLocation(0), SourceLocation(18)])
def test_what_the_source_does_not_have_is_left_out(loc) -> None:
    assert _TEXT.definition(loc) == _TEXT.signature(loc) == _TEXT.statements([loc]) == []


def test_another_language_gives_the_line_itself() -> None:
    text = SourceText(["function f: integer; {", "begin 'x", "end;"], False)
    assert text.signature(SourceLocation(1)) == ["function f: integer; {"]
