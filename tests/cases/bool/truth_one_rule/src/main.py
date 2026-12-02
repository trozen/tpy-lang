# bool(x) is the truth test `if x:` applies, for every value: CPython's
# __bool__, else __len__() != 0, else True. str defines no __bool__.
from typing import Any
from tpy import int32, int64, uint64
from fixtures import Plain, Flag, Bag, Mode, Color
import part_boundaries
import part_optionals_unions
import part_generics_positions
import part_ptr
import part_results
import part_protocols
import part_result_values
import part_calls


class Point:
    def __init__(self, x: int32, y: int32) -> None:
        self.x = x
        self.y = y


class Loud(str):
    # a str subclass's own __bool__ comes before str's length
    def __bool__(self) -> bool:
        print("core loud called")
        return True


class WideLen:
    # a length past int32 is non-zero
    def __len__(self) -> int64:
        return 4294967296


class NegLen:
    def __len__(self) -> int32:
        return -1


class HugeLen:
    def __len__(self) -> uint64:
        return 18446744073709551615


class IntBool:
    def __bool__(self) -> int32:  # tpyc: warning(/returns 'int32', not bool/)
        return 0


class Sub(int):  # tpyc: warning(/'Sub.__bool__' hides 'int.__bool__'/)
    # an int subclass's own __bool__ decides at every truth position (its
    # base's is what an `int` reference would run)
    def __bool__(self) -> bool:
        return True


def check[T](x: T) -> bool:
    # an unbounded T: the one truth test
    return bool(x)  # tpyc: ok


def classes() -> None:
    # every class has a truth test: no dunder is True
    print("core plain", bool(Plain(0)), bool(Point(1, 2)), not Plain(0))  # tpyc: ok
    print("core dunder", bool(Flag(False)), bool(Flag(True)), bool(Bag(0)), bool(Bag(3)), not Bag(0))
    print("core open", check(Point(0, 0)), check(Flag(False)), check(Bag(0)), check(0))
    print("core wide", bool(WideLen()))  # tpyc: ok
    loud = bool(Loud())  # tpyc: ok
    print("core loud", loud)


def strs() -> None:
    # str's truth is its length
    s = ""
    t = "x"
    print("core str", bool(s), bool(t), not s, check(s), check(t))  # tpyc: ok
    if t:
        print("core str if")


def enums() -> None:
    # an int-mixin member is its value, a plain member is true
    off = Mode.OFF
    black = Color.BLACK
    print("core enum", bool(off), bool(Mode.ON), bool(black), check(off), check(black))  # tpyc: ok
    if not off:
        print("core enum not")


def builtins() -> None:
    # all / any / filter(None) take any element type
    print("core all", all([Plain(1), Plain(2)]), any([Flag(False)]), all([Bag(1), Bag(0)]))  # tpyc: ok
    subs = [Sub(0), Sub(0)]
    # list() copies the filtered elements, where CPython's list shares them
    print("core all sub", all(subs), any(subs), len(list(filter(None, subs))))  # tpyc: warning(/copies Sub elements/)
    a: Any = Sub(0)
    if a:
        print("core any sub")
    print("core range", bool(range(0)), bool(range(3)), bool(range(5, 1)), not range(0))  # tpyc: ok


def errors() -> None:
    # a bad __len__ / __bool__ result raises as CPython's truth test does
    try:
        print(bool(NegLen()))
    except ValueError:
        print("core neg len ValueError")
    try:
        print(bool(HugeLen()))
    except OverflowError:
        print("core huge len OverflowError")
    try:
        print(bool(IntBool()))
    except TypeError:
        print("core int bool TypeError")


def main() -> None:
    classes()
    strs()
    enums()
    builtins()
    errors()
    part_boundaries.main()
    part_optionals_unions.main()
    part_generics_positions.main()
    part_ptr.main()
    part_results.main()
    part_protocols.main()
    part_result_values.main()
    part_calls.main()


main()
