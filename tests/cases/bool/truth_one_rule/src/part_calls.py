# The truth test calls a dunder as the explicit zero-argument call does: a
# `__bool__` needing an argument raises TypeError when tested, one taking
# *args / **kwargs is called with none (also where a generic erases the
# class), and a `__len__` result held in an `Any` is read as CPython reads
# it (an `__index__` object through its `__index__`, an IntEnum as its
# integer); boxing a class whose `__index__` no call resolves still builds.
from enum import IntEnum
from typing import Any, TypedDict, Unpack
from tpy import int32, dispatch, auto_readonly, readonly


class Num(IntEnum):
    ZERO = 0


class NeedsArg:
    def __bool__(self, number: int32) -> bool:
        return False


class Index:
    def __index__(self) -> int32:
        print("calls: __index__ ran")
        return 0


class AnyIndexLen:
    def __len__(self) -> Any:
        return Index()


class AnyEnumLen:
    def __len__(self) -> Any:
        return Num.ZERO


class Tie:
    def __init__(self) -> None:
        pass

    # two variants tie for the zero-argument call
    @dispatch
    def __index__(self) -> int32:
        return 1

    @dispatch
    def __index__(self, k: int32 = 0) -> int32:
        return 2


class Opts(TypedDict, total=False):
    k: int32


class VarBool:
    def __init__(self) -> None:
        pass

    def __bool__(self, *args: int32) -> bool:
        return len(args) > 0


class KwBool:
    def __init__(self) -> None:
        pass

    def __bool__(self, **kw: Unpack[Opts]) -> bool:
        return "k" in kw


class Pair:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    # an `@auto_readonly` pair: its mutable half runs the readonly body, so
    # it is no writing truth dunder
    @auto_readonly
    def __bool__(self) -> bool:  # tpyc: ok
        return self.n == 0


def ro_pair(p: readonly[Pair]) -> bool:
    return bool(p)


def kept[T](xs: list[T]) -> int32:
    n = 0
    for _ in filter(None, xs):
        n += 1
    return n


def main() -> None:
    # a required-argument __bool__ through a box raises when tested (at a
    # known type the call is refused: error_truth_required_argument)
    needs: Any = NeedsArg()  # tpyc: ok
    try:
        t = bool(needs)
        print("calls: required argument", t)
    except TypeError:
        print("calls: required argument TypeError")
    # an Any __len__ result holding an __index__ object, then an IntEnum
    t = bool(AnyIndexLen())  # tpyc: ok
    print("calls: Any __index__ result", t)
    print("calls: Any IntEnum result", bool(AnyEnumLen()))  # tpyc: ok
    boxed: Any = Tie()  # tpyc: ok
    print("calls: boxed tying __index__", boxed is not None)
    # called with no arguments, where the class is known and where it is not
    print("calls: *args", bool(VarBool()), kept([VarBool()]))  # tpyc: ok
    print("calls: **kwargs", bool(KwBool()), kept([KwBool()]))  # tpyc: ok
    prs = [Pair()]
    pr = prs[0]
    # through a mutable and a readonly receiver and erased in any()
    print("calls: auto_readonly", bool(pr), ro_pair(pr), any(prs))  # tpyc: ok
