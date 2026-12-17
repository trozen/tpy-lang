# A holder of a readonly object never gives it away: each owning sink here
# copies it (warned), with output CPython matches.
from typing import Callable, Iterable

from tpy import Own, copy, copy_iter, int32, readonly

from fixtures import (A, N, keep, keepn, mk, mkh, mklist, mkn, show, take,
                      takeh)
import part_bindings
import part_frames
import part_literals
import part_mixed
import part_optional
import part_pins
import part_positions
import part_tuple


# return at `-> Own[A]`: a copy, last use or not.
def local_return() -> Own[A]:
    p: readonly[A] = A(2)
    return p  # tpyc: warning(/copies A into owned storage/)


# a return under `finally`: the copy is made before the `finally` runs.
def local_finally() -> Own[A]:
    p: readonly[A] = A(3)
    try:
        return p  # tpyc: warning(/copies A into owned storage/)
    finally:
        print("local finally")


# `del` unbinds the name; the object lives to the end of the scope.
def local_del() -> None:
    p: readonly[A] = A(4)
    del p  # tpyc: ok
    print("local del")


# an escaping closure copies the holder's object, never takes it over.
def local_closure() -> Callable[[], int32]:
    p: readonly[A] = A(5)

    def g() -> int32:  # tpyc: warning(/copies 'p' when it is created; later changes to the original are not seen by 'g'/)
        return p.v
    return g


# `copy()` at a holder's last use is the copy, never "unnecessary".
def last_use_copy() -> None:
    p: readonly[A] = A(6)
    print("last use copy", take(copy(p)))  # tpyc: ok


# a fresh readonly result builds storage declared readonly directly; an
# unannotated container holds it readonly, built in place; a name bound to
# it copies (warned) at a mutable owning sink.
def fresh() -> None:
    print("fresh keep", keep(mk(8)))  # tpyc: ok
    ys = [mk(9)]  # tpyc: ok
    show("fresh list", ys[0])
    x = mk(10)
    print("fresh named", take(x))  # tpyc: warning(/copies A into owned storage/)
    for e in mklist(11):  # tpyc: ok
        show("fresh for", e)


# `copy()` of a fresh readonly result is a real copy: `__copy__` runs once.
def fresh_copy() -> None:
    print("fresh copy", takeh(copy(mkh(1))))  # tpyc: ok


# a fresh @nocopy readonly result builds directly into readonly storage.
def fresh_nocopy() -> None:
    print("fresh nocopy keep", keepn(mkn(11)))  # tpyc: ok
    p: readonly[N] = mkn(12)  # tpyc: ok
    print("fresh nocopy local", p.n)
    xs: list[readonly[N]] = [mkn(13)]  # tpyc: ok
    print("fresh nocopy list", xs[0].n)


# an `Own[readonly[A]]` parameter: `del` unbinds it, a return under
# `finally` copies before the `finally` runs.
def param_del(a: Own[readonly[A]]) -> None:
    del a  # tpyc: ok
    print("param del")


def param_finally(a: Own[readonly[A]]) -> Own[A]:
    try:
        return a  # tpyc: warning(/copies A into owned storage/)
    finally:
        print("param finally")


def take_all(it: readonly[Iterable[Own[A]]]) -> int32:
    s = 0
    for x in it:
        x.v += 1
        s += x.v
    return s


# an owning element slot takes a named readonly container's elements by
# copy; a fresh one reaches it through `copy()` / `copy_iter()`.
def owning_slot() -> None:
    xs = mklist(20)
    print("owning slot named", take_all(xs))  # tpyc: warning(/copies A elements/)
    print("owning slot copy", take_all(copy(mklist(22))))  # tpyc: ok
    ys: list[A] = []
    ys.extend(copy_iter(mklist(24)))  # tpyc: ok
    ys[0].v += 1
    show("owning slot extend", ys[0])


def main() -> None:
    r = local_return()
    r.v += 1
    show("local return", r)
    show("local finally", local_finally())
    local_del()
    print("local closure", local_closure()())
    last_use_copy()
    fresh()
    fresh_copy()
    fresh_nocopy()
    param_del(A(13))
    show("param finally", param_finally(A(14)))
    owning_slot()
    part_literals.main()
    part_bindings.main()
    part_positions.main()
    part_optional.main()
    part_frames.main()
    part_tuple.main()
    part_pins.main()
    part_mixed.main()


main()
