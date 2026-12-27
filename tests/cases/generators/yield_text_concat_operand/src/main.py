# A text `+` keeps neither operand: at a `yield` a temporary the operand views
# dies before the value is delivered, and an operand gets no frame slot.
from typing import Iterator
from tpy import Own, String, StrView, char, int32


class Src:
    text: str

    def __init__(self, i: int32) -> None:
        self.text = "src" + str(i)

    def __del__(self) -> None:
        print("del", self.text)


class Label:
    text: str

    def __init__(self) -> None:
        self.text = "label" * 10


def view(s: Src) -> StrView:
    return s.text


def fresh() -> Own[Label]:
    return Label()


# view + view of a temporary
def views(v: str) -> Iterator[str]:
    yield StrView(v) + view(Src(1))  # "del" prints before the value arrives
    print("views: resumed")
    yield "end"


# String + view of a temporary
def strings(v: str) -> Iterator[str]:
    s = String(v)
    yield s + view(Src(2))
    print("strings: resumed")
    yield "end"


# char + view of a temporary
def chars(c: char) -> Iterator[str]:
    yield c + view(Src(3))
    print("chars: resumed")
    yield "end"


# a literal operand
def literals(c: char, v: str) -> Iterator[str]:
    yield c + StrView("literal")
    yield StrView(v) + StrView("literal")


# The explicit dunder takes the view of a temporary the operator takes. No
# `char` receiver: BUGS.md#char-dunder-call-refused.
def explicit(v: str) -> None:
    print("str", v.__add__(StrView(fresh().text)))  # tpyc: ok
    s = String(v)
    print("String", s.__add__(StrView(fresh().text)))  # tpyc: ok
    w = StrView(v)
    print("StrView", w.__add__(StrView(fresh().text)))  # tpyc: ok


def main() -> None:
    for t in views("a-"):
        print("views: got", t)
    for t in strings("b-"):
        print("strings: got", t)
    for t in chars("c"):
        print("chars: got", t)
    for t in literals("x", "y-"):
        print("literals: got", t)
    explicit("z-")


main()
