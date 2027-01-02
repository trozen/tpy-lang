# A native function may take a text or an `int` by value, and C++ would move it out of an object
# without a name, whose `__del__` still reads it. So it stays there.
from tpy import *
from tpy.extern import native


@native("tpy::__str__")
def text(s: str) -> str: ...


@native(cpp_template="::tpy::BigInt({0})")
def same(n: int) -> int: ...


class Ends:
    n: int
    t: str

    def __init__(self, n: int) -> None:
        self.n = n
        self.t = "a text that is long enough for the heap"

    def __del__(self) -> None:
        print("end", self.n)
        print("end", self.t)


class Plain:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Holder:
    e: Ends

    def __init__(self, n: int) -> None:
        self.e = Ends(n)


def main() -> None:
    # By the name of a C++ function.
    s = text(Ends(1).t)
    print("name", s)
    # By a template.
    n = same(Ends(2).n)
    print("template", n)
    # In an object in one.
    n = same(Holder(3).e.n)
    print("inner", n)
    for i in range(same(Ends(4).n)):
        print("range", i)
    # Nothing runs at the end of this one: C++ may take the number.
    n = same(Plain(5).n)
    print("plain", n)
    # One with a name is never moved without a word.
    e = Ends(6)
    n = same(e.n)
    print("named", n)


main()
