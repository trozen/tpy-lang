# Where a `__del__` runs at another moment than under CPython, which ends an object with its last
# name.
from tpy import *


class Ends:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        print("end", self.name)


class Inner:
    n: int32

    def __init__(self) -> None:
        self.n = 1


class Holder:
    i: Inner

    def __init__(self) -> None:
        self.i = Inner()

    def __del__(self) -> None:
        self.i.n += 10
        print("holder", self.i.n)


def look(s: str) -> int32:
    return len(s)


def without_a_name() -> None:
    # CPython ends it before `print` starts.
    print("statement", Ends("of a statement").name)


def reverse() -> None:
    a = Ends("first")
    b = Ends("second")
    print("reverse", a.name)
    print("reverse", b.name)


class Keeps:
    e: Ends

    def __init__(self, e: Own[Ends]) -> None:
        self.e = e


def takes(e: Own[Ends]) -> None:
    k = Keeps(e)
    print("takes", k.e.name)


def handed_over() -> None:
    e = Ends("handed over")
    takes(e)
    # Under CPython the name `e` still holds it here.
    print("handed over", "after")


def in_a_block(c: bool) -> None:
    if c:
        e = Ends("of a block")
        print("block", e.name)
    # Under CPython the name `e` still holds it here.
    print("block", "after")


def inner() -> Own[Inner]:
    # The object has to end whole, so the caller gets a copy of a part of it.
    return Holder().i  # tpyc: warning(/copies Inner/)


# The other moment changes a value, too: what a `__del__` adds is there too early or too late.
total = 0


class Adds:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        global total
        total += self.n


def number(a: Adds) -> int32:
    return a.n


def early(c: bool) -> None:
    if c:
        a = Adds(5)
        a.n += 1
    # Ended with the block: 6. Under CPython the name `a` still holds it: 0.
    print("early", total)


class Holds:
    a: Adds

    def __init__(self, a: Own[Adds]) -> None:
        self.a = a


def eats(a: Own[Adds]) -> None:
    h = Holds(a)
    h.a.n += 1


def moved_on() -> None:
    global total
    total = 0
    a = Adds(5)
    h = Holds(a)
    # Ended with its new place. Under CPython the name `a` still holds it: 0.
    h.a = Adds(1)
    print("moved on", total)
    b = Adds(100)
    eats(b)
    # And here `b`: 0.
    print("moved on", total)


def rounds() -> None:
    global total
    total = 0
    k = 0
    while total < 3:
        # Ends with its round. Under CPython it lives until the next one is there: a round more.
        a = Adds(1)
        k += a.n
    print("rounds", k)


def late() -> None:
    global total
    total = 10
    # CPython ends the object before the store, which leaves 1.
    total = number(Adds(1))
    print("late", total)


if look("of a block of the module") > 0:
    m = Ends("of a block of the module")
    print("module", m.name)
# Under CPython the variable `m` still holds it here.
print("module", "after")


def main() -> None:
    without_a_name()
    reverse()
    handed_over()
    in_a_block(True)
    i = inner()
    print("copied", i.n)
    early(True)
    moved_on()
    rounds()
    late()


main()
