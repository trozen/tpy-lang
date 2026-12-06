# Each way of binding a truth dunder -- a @cpp_template, a function=True
# free function, a class in a C++ namespace, a parameter the stub defaults,
# a C int result declared bool -- at every position where the class is
# known; all / any / filter(None) answer by the C++ type
# (BUGS.md#native-truth-erased-in-generics).
from typing import Any
from tpy import int32, Ptr, copy, take_ptr
from fixtures import Lamp, Crate, Shelf, Dflt, CHandle, Root


def lamp_row(f: Lamp, t: Lamp, o: Lamp | None, u: Lamp | int32,
        p: Ptr[Lamp], xs: list[Lamp]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("cpp_template:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def crate_row(f: Crate, t: Crate, o: Crate | None, u: Crate | int32,
        p: Ptr[Crate], xs: list[Crate]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("function=True:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def shelf_row(f: Shelf, t: Shelf, o: Shelf | None, u: Shelf | int32,
        p: Ptr[Shelf], xs: list[Shelf]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("namespace:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def dflt_row(f: Dflt, t: Dflt, o: Dflt | None, u: Dflt | int32,
        p: Ptr[Dflt], xs: list[Dflt]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("defaulted arg:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def chandle_row(f: CHandle, t: CHandle, o: CHandle | None, u: CHandle | int32,
        p: Ptr[CHandle], xs: list[CHandle]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("C int -> bool:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))
    # the explicit call gives a TPy bool too, compared as one
    print("  explicit:", f.__bool__() == True, t.__bool__() == True, t.__bool__())
    # map(bool) over a list parameter not declared readonly (`CHandle&` elements)
    print("  map(bool) over a parameter:", list(map(bool, xs)))


def undecorated_row() -> None:
    a = Root()
    # an undecorated member binding's host int result is converted to the
    # bool its stub declares, as a decorated binding's is
    print("undecorated:", bool(a), a.flag() == True)  # tpyc: ok


def main() -> None:
    lamp_f = Lamp(False)
    lamp_xs = [Lamp(False), Lamp(True)]
    lamp_row(lamp_f, Lamp(True), lamp_f, lamp_f, take_ptr(lamp_f), lamp_xs)
    print("  map(bool):", list(map(bool, lamp_xs)))  # tpyc: ok
    crate_f = Crate(0)
    crate_xs = [Crate(0), Crate(5)]
    crate_row(crate_f, Crate(5), crate_f, crate_f, take_ptr(crate_f), crate_xs)
    print("  map(bool):", list(map(bool, crate_xs)))  # tpyc: ok
    shelf_f = Shelf(0)
    shelf_xs = [Shelf(0), Shelf(4)]
    shelf_row(shelf_f, Shelf(4), shelf_f, shelf_f, take_ptr(shelf_f), shelf_xs)
    print("  map(bool):", list(map(bool, shelf_xs)))  # tpyc: ok
    dflt_f = Dflt(2)
    dflt_xs = [Dflt(2), Dflt(3)]
    dflt_row(dflt_f, Dflt(3), dflt_f, dflt_f, take_ptr(dflt_f), dflt_xs)
    print("  map(bool):", list(map(bool, dflt_xs)))  # tpyc: ok
    chandle_f = CHandle(-1)
    chandle_xs = [CHandle(-1), CHandle(3)]
    chandle_row(chandle_f, CHandle(3), chandle_f, chandle_f, take_ptr(chandle_f), chandle_xs)
    print("  map(bool):", list(map(bool, chandle_xs)))  # tpyc: ok
    undecorated_row()
