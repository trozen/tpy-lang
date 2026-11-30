# The storage guards beside the trait form: a `T | None` a caller reads where
# `T | None` is no Optional of `T`, and a callable's Optional result bound
# into a pointer trait form (BUGS.md#runtime-value-type-disagrees).
from typing import Callable
from tpy import int32, readonly


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class Opt[T]:
    v: T | None

    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)


class CbBox[T]:
    def __init__(self, f: Callable[[], T | None]) -> None:
        self.f = f

    def empty(self) -> bool:
        return self.f() is None


def field_read[T](x: T) -> bool:
    return Opt[T](x).v is None


def box_empty[T](x: T) -> bool:
    b = CbBox[T](lambda: x)  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)
    return b.empty()


def cb_result[T](x: T) -> bool:
    f: Callable[[], T | None] = lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)
    g: T | None = f()
    return g is None


def cb_unpacked[T](x: T) -> bool:
    f: Callable[[], T | None] = lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)
    g: T | None = None
    n = 0
    n, g = 1, f()
    return g is None


def ro(c: readonly[C]) -> None:
    print(cb_result(c))  # tpyc: error(/'cb_result' does not yet support `T = readonly\[C\]` for its `T \| None` local 'g' bound to a callable's result/)
    # an unpack target is named as the program spells it
    print(cb_unpacked(c))  # tpyc: error(/'cb_unpacked' does not yet support `T = readonly\[C\]` for its `T \| None` local 'g' bound to a callable's result/)


def main() -> None:
    # at `T = None`: a field read and a callable field's result
    print(field_read(None))  # tpyc: error(/'Opt' does not yet support `T = None` for its `T \| None` field 'v'/)
    print(box_empty(None))  # tpyc: error(/'CbBox.empty' does not yet support `T = None` for its `T \| None` field 'f' result/)
    # the same at a value payload compiles
    print(field_read(1), box_empty(1))
    ro(C(1))
