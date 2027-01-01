# The truth of objects: `__bool__`, `__len__`, or True.
from tpy import *


class Flag:
    # Its test shows that it runs, and turns itself off.
    name: str
    left: int32

    def __init__(self, name: str, left: int32) -> None:
        self.name = name
        self.left = left

    def __bool__(self) -> bool:
        print("test", self.name)
        return self.left > 0

    def use(self) -> "Flag":
        self.left -= 1
        return self


class Bag:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> int32:
        return self.n


class Both:
    # With both methods `__bool__` counts.
    def __len__(self) -> int32:
        return 0

    def __bool__(self) -> bool:
        return True


class Neither:
    n: int32 = 0


class Holder:
    flag: Flag
    is_on: bool

    def __init__(self, flag: Flag) -> None:
        self.flag = Flag("own", 1)
        # In a constructor.
        self.is_on = bool(flag and self.flag)

    def is_off(self) -> bool:
        # In a method, of a field.
        return not self.flag


def make(name: str, n: int32) -> Own[Flag]:
    print("make", name)
    return Flag(name, n)


def nothing() -> Own[Neither]:
    print("nothing")
    return Neither()


def say(name: str, x: bool) -> None:
    print(name, x)


def is_any(a: Flag, b: Flag) -> bool:
    # As the result.
    return bool(a or b)


def conditions(a: Flag, b: Flag, c: bool) -> None:
    if a:
        print("if a")
    if not b:
        print("if not b")
    # Each operand is tested once, and the second only if it is needed.
    if a and b:
        print("never")
    elif a or b:
        print("a or b")
    if c and not (a and b):
        print("not both")
    if not make("new", 0):
        print("not new")
    while a.use():
        print("round", a.left)
    print("after", a.left)
    # A new object for each test.
    n = 2
    while make("round", n):
        n -= 1
    print("after", n)


def values(a: Flag, b: Flag, c: bool) -> None:
    x = bool(a)
    print("bool:", x)
    x = bool(b)
    print("bool:", x)
    x = not a
    print("bool:", x)
    # Each operand is tested once. CPython tests one that decides before the last a second time, so
    # none here does that.
    x = bool(a and b)
    print("and:", x)
    x = not (b or a)
    print("or:", x)
    x = bool(a and a and b)
    print("three:", x)
    x = bool((b or a) and b)
    print("three:", x)
    x = bool(c and a)
    print("three:", x)
    # Here the `and` and the `or` are values themselves, of bools.
    x = c and not a
    print("not:", x)
    x = not not b or c
    print("not:", x)
    # As an argument.
    say("given:", bool(b or a))
    say("given:", is_any(b, a))


def lengths() -> None:
    bag = Bag(0)
    print("len:", bool(bag))
    print("len:", not bag)
    print("len:", bool(Both()))
    bag.n = 2
    while bag:
        bag.n -= 1
    print("len:", bag.n)
    print("len:", bool(bag) or bool(Bag(3)))


def neither(n: Neither) -> None:
    if n:
        print("neither")
    # What gives the object runs.
    x = bool(nothing())
    print("neither:", x)
    x = not nothing()
    print("neither:", x)
    x = bool(n and nothing())
    print("neither:", x)


def main() -> None:
    a = Flag("a", 3)
    conditions(a, Flag("b", 0), True)
    a.left = 1
    values(a, Flag("b", 0), True)
    lengths()
    neither(Neither())
    h = Holder(a)
    print("holder:", h.is_on)
    x = h.is_off()
    print("holder:", x)
    h.flag.left = 0
    x = h.is_off()
    print("holder:", x)
