# hasattr of a declared field, as an argument of a call through a module: the
# call takes the decided answer in the slot the hasattr was written in.
from typing import Iterator

import shows


class C:
    x: int

    def __init__(self) -> None:
        self.x = 1

    def method(self) -> None:
        # method: the receiver is `self`
        shows.show(hasattr(self, "x"))


def gen(c: C) -> Iterator[int]:
    # generator
    shows.show(hasattr(c, "x"))
    yield 1


def main() -> None:
    c = C()
    # overloaded function
    shows.show(hasattr(c, "x"))
    shows.show(hasattr(c, "missing"))
    # one signature
    shows.plain(hasattr(c, "x"))
    # keyword
    shows.plain(x=hasattr(c, "x"))
    # keyword, overloaded function
    shows.show(x=hasattr(c, "x"))
    # inside an operator, a conditional expression, a short circuit
    shows.show(not hasattr(c, "x"))
    shows.show(True if hasattr(c, "x") else False)
    shows.show(hasattr(c, "x") and hasattr(c, "missing"))
    c.method()
    for i in gen(c):
        # loop body
        shows.plain(hasattr(c, "x"))

    def inner() -> None:
        # nested def
        shows.show(hasattr(c, "x"))

    inner()


main()
# module-level statement
TOP = C()
shows.show(hasattr(TOP, "x"))
