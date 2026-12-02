# Truth tests through folded and/or, and through a ternary over values of
# different classes.
from typing import Self
from tpy import Own


class C:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        print("C.__bool__")
        return self.v


class E:
    def __len__(self) -> int:
        print("E.__len__")
        return 0


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v


def folded() -> None:
    x = C(True)
    y = C(False)
    # the decided select's live operand is the tested value
    a = bool(True and x)
    print("fold and", a)
    t = bool(y if True else x)
    print("fold ternary", t)
    n = not (True and y)
    print("fold not", n)
    k = Tok(True)
    j = Tok(False)
    # a consuming __bool__ on the live operand is its one call
    c = bool(True and k)  # tpyc: ok
    d = bool(j if True else Tok(True))  # tpyc: ok
    print("fold consuming", c, d)


def hetero(f: bool, x: C, y: E) -> None:
    # each arm is tested by its own class's test
    r = bool(x if f else y)
    print("hetero", r)
    n = not (x if f else y)
    print("hetero not", n)


def consuming_in_call() -> None:
    k = Tok(True)
    # the test of `k` is built once although max ranks its overloads
    print("consume max", max(1 if k else 2, 0))


def main() -> None:
    folded()
    hetero(True, C(False), E())
    hetero(False, C(True), E())
    consuming_in_call()
