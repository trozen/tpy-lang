# A narrowed `Any` is readonly[P] in an `and` condition as in the branch: the
# condition's cast is const, so it picks the @readonly twin of an overload.
from typing import Any
from tpy import int32, readonly, dispatch


class Q:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    @readonly(False)
    def test(self) -> bool:
        self.n += 1
        return False

    @dispatch
    @readonly
    def test(self) -> bool:
        return True


def guard(v: Any) -> bool:
    # `if` condition: the operand after the isinstance reads the readonly view
    if isinstance(v, Q) and v.test():  # tpyc: ok
        return True
    return False


def chained(v: Any, c: bool) -> bool:
    # `elif` condition
    if c:
        return False
    elif isinstance(v, Q) and v.test():  # tpyc: ok
        return True
    return False


def branch(v: Any) -> bool:
    # the branch body: the twin the condition must agree with
    if isinstance(v, Q):
        return v.test()  # tpyc: ok
    return False


class R:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    @readonly(False)
    def test(self) -> bool:
        self.n += 1
        print("R mutable twin")
        return False

    @dispatch
    @readonly
    def test(self) -> bool:
        print("R readonly twin")
        return True


def cleared(v: Any) -> bool:
    # a later operand clears the branch fact; `v.test()` still ran readonly
    if isinstance(v, R) and v.test() and isinstance(v, int32):  # tpyc: ok
        return True
    return False


def dead(v: Any) -> bool:
    # a condition that is never true still runs its operands readonly
    if isinstance(v, R) and v.test() and False:  # tpyc: ok
        return True
    return False


def main() -> None:
    print("if", guard(Q()))
    print("elif", chained(Q(), False))
    print("branch", branch(Q()))
    c = cleared(R())
    print("cleared", c)
    d = dead(R())
    print("dead", d)


main()
