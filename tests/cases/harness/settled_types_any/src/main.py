# The settled type of a literal boxed by `Any(...)`, and of each literal of a
# select boxed inside an overloaded call's argument, met at the probe and
# again at the winner. `Any(...)` is TPy-only, so this case has no CPython phase.
from typing import Any, cast
from tpy import int32, int64, dispatch


@dispatch
def take(a: Any, b: int32) -> int32:
    return b


@dispatch
def take(a: int64, b: int64) -> int64:
    return b


def main(c: bool) -> None:
    # a select boxed into Any, an argument of an overloaded call
    print("a_select", take(Any(110 if c else 111), 112))  # tpyc: settled(110: int32) settled(111: int32) settled(112: int32)
    # the nearest shape: the box built outside the call
    box = Any(113 if c else 114)  # tpyc: settled(113: int32) settled(114: int32)
    print("a_plain", take(box, 115))
    # a boxed literal is an int, a cast one the cast's type, a tuple's its own
    a, b, d = Any(116), Any(cast(int64, 117)), Any((118, 119))  # tpyc: settled(116: int) settled(117: int64) settled(118: int32) settled(119: int32)
    print("a_lit", cast(int, a), cast(int64, b), d)


main(True)
