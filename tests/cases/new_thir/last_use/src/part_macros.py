# The steps of a macro are statements of the function that calls it.
from tpy import *
from last_macros import marked, peek


class Doc:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


def read_afterwards(d: Doc, a: str) -> None:
    t = a + ", for a macro"
    # The macro changes a text of its own.
    marked(t)
    d.text = t


def last_in_a_macro(a: str) -> str:
    t = a + ", for a macro"
    # Nobody needs `t` after the macro.
    return marked(t)


def twice_in_a_macro(a: str) -> None:
    t = a + ", for a macro"
    # Two variables of the macro start with it.
    peek(t)


def macros():
    print("macros")
    d = Doc("empty")
    read_afterwards(d, "a text")
    print(d.text)
    print(last_in_a_macro("a text"))
    twice_in_a_macro("a text")
    # A short one is inside the variable, so a second name for it would notice a move.
    twice_in_a_macro("a")
