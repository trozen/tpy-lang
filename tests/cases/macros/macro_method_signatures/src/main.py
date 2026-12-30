# A macro asking for a method gets every version of it, each with its
# parameters and marks; signature_mac.py holds the expected lists and refuses
# a difference.
from tpy import auto_readonly, dispatch, int32, int64, readonly

import part_hiding
import part_shapes
from part_shapes import Base
from signature_mac import (check_versions, version_count, x_as_key,
                           x_as_readonly_result)


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Table[T]:
    item: Item

    def __init__(self) -> None:
        self.item = Item(1)

    @auto_readonly
    def at(self, k: list[T]) -> Item:
        return self.item

    @dispatch
    @readonly(False)
    def hand(self, k: list[T]) -> Item:
        return self.item

    @dispatch
    @readonly
    def hand(self, k: readonly[list[T]]) -> readonly[Item]:
        return self.item

    # Asked from inside, the class answers in its own parameter.
    @check_versions
    def inside(self) -> int32:
        return self.item.n


# A readonly pair is two entries, generated or written by hand; a field and
# an unknown name have none.
@check_versions
def pairs(t: Table[int32]) -> int32:
    t.at([1]).n += 1
    t.hand([1]).n += 1
    return t.item.n


# `d.get(k, 0)` has a readonly version only, so none may be left out.
@check_versions
def builtins(d: dict[str, int32], xs: list[int32]) -> int32:
    return d.get("a", 0) + xs[0]


# A parameter's type declares a local: alone, `x = 0` is an int32.
@x_as_key
def declared_by_param(b: Base[int64]) -> None:
    x = 0  # tpyc: type(int64)
    print("declared_by_param", b.echo(x))


# The readonly version's result: `r.at()` fits no local declared `Item`.
@x_as_readonly_result
def declared_by_result(t: Table[int32], r: readonly[Table[int32]]) -> None:
    x = r.at([1])  # tpyc: type(/readonly\[Item\]/)
    print("declared_by_result", x.n)


# A call macro asking about its caller's first parameter.
def asked_by_call(t: Table[int32]) -> int32:
    return version_count("at")


def main() -> None:
    t = Table[int32]()
    print("pairs", pairs(t))
    print("inside", t.inside())
    print("builtins", builtins({"a": 1}, [2]))
    declared_by_param(Base[int64](1))
    declared_by_result(t, t)
    print("asked_by_call", asked_by_call(t))
    part_shapes.main()
    part_hiding.main()


main()
