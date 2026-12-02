# A @native class whose stub defines neither __bool__ nor __len__ is true,
# whatever its C++ type: an empty std::vector alias, or a class with its own
# false `explicit operator bool`, tests True at every position where its
# class is known, and a pointer to it is true when non-null. That fact never
# reaches another type: a binding of `int32_t` or of a std::vector alias
# leaves Ptr[int32] / Ptr[list[int32]] testing their pointee. Inside a
# generic and in all / any / filter(None) the C++ type answers
# (native_truth_forwarded, part_erased).
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Any
from tpy import Ptr, int32, copy, take_ptr
from tpy.extern import native


@native("int32_t")
class Handle:
    pass


@native("IntVec")
class IntVec:
    pass


@native
class Opaque:
    pass


@native
class Lit:
    pass


@native
class Row:
    pass


@native
class Bags(list[int32]):
    pass


def count_rows(ps: list[Ptr[Row]]) -> int32:
    # a pointer to a binding no truth operation takes (a C array): non-null
    return len(list(filter(None, ps)))  # tpyc: ok


def ptr_bags(p: Ptr[Bags]) -> bool:
    # a pointer to a list subclass binding: the list's truth, never its
    # host's own __bool__
    return bool(p)  # tpyc: ok


@native
class MyVec[T](list[T]):
    pass


def generic_bags(v: MyVec[int32], o: MyVec[int32] | None) -> None:
    # a generic list subclass binding: the list's truth at the instance's
    # type argument, plain and Optional
    print("MyVec[int32]:", bool(v), not v, bool(o))  # tpyc: ok


def stored_bags(label: str, xs: list[Bags | None]) -> None:
    # stored Optional elements of it, in a loop and a comprehension
    out: list[bool] = []
    for x in xs:
        out.append(bool(x))  # tpyc: ok
    print(label, out, [bool(x) for x in xs])


class SubLit(Lit):
    # a TPy class deriving it, with no dunder of its own
    pass


class MyErr(Exception):
    def __bool__(self) -> bool:
        return False


def ptr_int(p: Ptr[int32]) -> bool:
    return bool(p)


def ptr_list(p: Ptr[list[int32]]) -> bool:
    return bool(p)


def ptr_err(p: Ptr[MyErr]) -> bool:
    return bool(p)


def count_present(p: Ptr[Opaque]) -> int32:
    # an opaque binding's pointers at a runtime position: non-null only
    ps: list[Ptr[Opaque]] = []
    ps.append(p)
    k = 0
    for _ in filter(None, ps):
        k += 1
    return k


def positions(v: IntVec, o: IntVec | None, p: Ptr[IntVec], vs: list[IntVec],
              l: Lit, s: SubLit) -> None:
    # every position where the class is known: True (a pointer: non-null)
    a: Any = copy(v)
    print("no dunder:", bool(v), not v, 1 if v else 0, bool(v or 0),
          len([1 for x in vs if x]), bool(o), bool(p),
          bool(a), bool(l), "if" if l else "else", bool(s), not s)


def main() -> None:
    v = IntVec()
    vs = [IntVec(), IntVec()]
    positions(v, v, take_ptr(v), vs, Lit(), SubLit())
    print("no dunder map(bool):", list(map(bool, vs)))  # tpyc: ok
    if v:  # tpyc: ok
        print("no dunder if: true")  # tpyc: ok
    # a pointer to a zero int32 / an empty list beside those bindings
    n = 0
    xs: list[int32] = []
    print("Ptr[int32] -> 0:", ptr_int(take_ptr(n)))  # tpyc: ok
    print("Ptr[list] -> []:", ptr_list(take_ptr(xs)))  # tpyc: ok
    print("filter(None) Ptr[Opaque]:", count_present(None))  # tpyc: ok
    # a class with its own __bool__ deriving a native one
    e = MyErr("x")
    print("Ptr[MyErr]:", ptr_err(take_ptr(e)))  # tpyc: ok
    rows: list[Ptr[Row]] = []
    rows.append(Ptr[Row]())
    print("filter(None) Ptr[Row]:", count_rows(rows))
    b = Bags()
    print("Ptr[Bags]:", ptr_bags(take_ptr(b)), ptr_bags(Ptr[Bags]()))
    bs: list[Bags | None] = [Bags(), None]
    stored_bags("stored Bags | None:", bs)
    # the stored element's later state is what the test reads
    first = bs[0]
    if first is not None:
        first.append(1)
    b.append(1)
    print("Ptr[Bags] after:", ptr_bags(take_ptr(b)))
    stored_bags("stored Bags after:", bs)
    mv = MyVec[int32]()
    generic_bags(mv, mv)
    # the binding's later state is what the test reads
    mv.append(1)
    generic_bags(mv, None)
    hs = [Handle(), Handle()]
    h = hs[0]
    # a binding of int32_t with no dunder: True, never the zero int's truth
    print("Handle over int32_t:", bool(h), 1 if h else 0, not h)  # tpyc: ok


main()
