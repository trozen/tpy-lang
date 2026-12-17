# copy() of a temporary runs the user `__copy__` exactly once at every
# spelling: into `Any`, an Optional result, a constructor, a tuple literal,
# a container literal's element, and a generic `copy()`.
from typing import Any, Callable, cast

from tpy import Own, copy, int32, readonly

from fixtures import C


def mk(v: int32) -> Own[readonly[C]]:
    return C(v)


def mko(present: bool) -> Own[readonly[C] | None]:
    if present:
        return C(5)
    return None


def to_any() -> Any:
    return copy(mk(1))  # tpyc: ok


def to_optional(present: bool) -> Own[C | None]:
    return copy(mko(present))  # tpyc: ok


def ctor() -> Own[C]:
    return copy(C(2))  # tpyc: ok


def gcopy[T](f: Callable[[], Own[T]]) -> Own[T]:
    return copy(f())  # tpyc: ok


def make() -> Own[C]:
    return C(6)


def main() -> None:
    c = cast(C, to_any())
    print("temp any", c.v)
    o = to_optional(True)
    n = to_optional(False)
    print("temp optional", o.v if o is not None else -1, n is None)
    print("temp ctor", ctor().v)
    t = copy((mk(3), 2))  # tpyc: ok
    print("temp tuple", t[0].v, t[1])
    xs = [copy(mk(4))]  # tpyc: ok
    xs.append(C(0))
    print("temp list elem", xs[0].v)
    d = {1: copy(mk(4))}  # tpyc: ok
    print("temp dict value", d[1].v)
    print("temp generic", gcopy(make).v)
