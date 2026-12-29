# A user function named `StrView` is a call like any other: the kept view is
# of what it returns, not of the literal it was given.
from typing import Iterator
import tpy
from tpy import int32


class Texts(list[tpy.StrView]):
    pass


def StrView(s: tpy.StrView) -> tpy.StrView:
    return s[1:]


def generator(xs: Texts) -> Iterator[int32]:
    # the user function's result at a kept position
    xs.append(StrView("xuser literal long enough for the heap"))
    yield 1


def main(fillers: list[str]) -> None:
    xs = Texts()
    for _ in generator(xs):
        pass
    for x in xs:
        print("user", x, len(fillers))
