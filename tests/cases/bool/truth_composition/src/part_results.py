# The result a truth dunder returns, checked as CPython checks it.
from tpy import Own, int32, readonly


class LenBool:
    # a bool is an integer length
    def __len__(self) -> bool:
        return True


class GenBool[T]:
    def __init__(self, v: T) -> None:
        # an open T may be a reference type, which the field copies
        self.v = v  # tpyc: warning(/may copy T into field/)

    def __bool__(self) -> readonly[T]:  # tpyc: ok
        return self.v


class Idx2:
    def __index__(self) -> int:
        print("Idx2.__index__")
        return 1


class Idx:
    def __index__(self) -> Own[Idx2]:
        print("Idx.__index__")
        return Idx2()


class IdxLen:
    # the __len__ result's __index__ is called once; its result must be an
    # integer itself
    def __len__(self) -> Own[Idx]:
        return Idx()


class Item:
    def __init__(self, x: int32) -> None:
        self.x = x


class Flag:
    ok: bool

    def __init__(self, it: Own[Item]) -> None:
        self.ok = it.x > 0
        self.it = it

    def __bool__(self) -> bool:
        return self.ok


class NoneBool:
    def __init__(self, it: Own[Item]) -> None:
        self.it = it

    # not bool: CPython's truth test of it raises TypeError, which the warning says
    def __bool__(self) -> None:  # tpyc: warning(/returns 'None', not bool/)
        return None


def consume(it: Own[Item]) -> Own[Flag]:
    return Flag(it)


def consume_bad(it: Own[Item]) -> Own[NoneBool]:
    return NoneBool(it)


def copied_args() -> None:
    it = Item(1)
    # a tested call copying its owned argument (a live local): the copy is
    # the argument's temporary, at `if`, `bool()` and a raising result
    if consume(it):  # tpyc: warning(/copies Item into owned storage/)
        print("res copied arg if", it.x)
    b = bool(consume(it))  # tpyc: warning(/copies Item into owned storage/)
    # the used `not` of the same call keeps its argument's temporary too
    n = not consume(it)  # tpyc: warning(/copies Item into owned storage/)
    try:
        if consume_bad(it):  # tpyc: warning(/copies Item into owned storage/)
            print("res copied arg raise: no")
    except TypeError:
        print("res copied arg raise TypeError", b, n)
    # the caller's object is still its own after the copies
    it.x = 5
    print("res copied arg after", it.x)


def main() -> None:
    copied_args()
    print("res len bool", bool(LenBool()))
    print("res generic bool", bool(GenBool(True)), bool(GenBool(False)))
    try:
        print(bool(IdxLen()))
    except TypeError:
        print("res index once TypeError")
