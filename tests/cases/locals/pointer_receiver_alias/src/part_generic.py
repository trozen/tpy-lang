# A generic element binding at a bare `T` binds as its reassignment twin
# does: a fresh copy at a value `T` (CPython's int is immutable; a `Ptr` is
# a value too), an alias of the element at a reference `T` -- straight-line,
# branch-, try-, for/else- or while/else-hoisted. Sync positions only. A
# local an escaping closure captures refers to the element instead of a
# slot the function owns.
from __future__ import annotations
from typing import Callable
from tpy import Own, Ptr, int32, readonly
from fixtures import A, aptr


def first_then_replace[T](xs: list[T], z: T) -> T:
    best = xs[0]  # tpyc: ok
    # Right: at a reference `T` the store copies `z` into the list.
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return best


def branch_then_replace[T](xs: list[T], c: bool, z: T) -> T:
    # A branch-hoisted binding binds as the straight-line one.
    if c:
        best = xs[0]
    else:
        best = xs[1]
    # Right: at a reference `T` the store copies `z` into the list.
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return best


def try_then_replace[T](xs: list[T], z: T) -> T:
    # A try-hoisted binding binds as the straight-line one.
    try:
        best = xs[0]
    except IndexError:
        best = z
    # Right: at a reference `T` the store copies `z` into the list.
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return best


def branch_touch[T](xs: list[T], c: bool, f: Callable[[T], None]) -> None:
    if c:
        best = xs[0]
    else:
        best = xs[1]
    f(best)


def touch_first[T](xs: list[T], f: Callable[[T], None]) -> None:
    best = xs[0]  # tpyc: ok
    f(best)


def for_else_then_replace[T](xs: list[T], z: T) -> T:
    # A for/else-hoisted binding binds as the straight-line one.
    for _ in range(1):
        best = xs[0]
        break
    else:
        best = xs[1]
    # Right: at a reference `T` the store copies `z` into the list.
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return best


def while_else_then_replace[T](xs: list[T], z: T) -> T:
    # A while/else-hoisted binding binds as the straight-line one.
    i = 0
    while i < 1:
        best = xs[0]
        break
    else:
        best = xs[1]
    # Right: at a reference `T` the store copies `z` into the list.
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return best


def try_touch[T](xs: list[T], f: Callable[[T], None]) -> None:
    # A try-hoisted binding at a reference `T` aliases the element.
    try:
        best = xs[0]
    except IndexError:
        best = xs[1]
    f(best)


def pick[T](xs: list[T], z: T, c: bool) -> T:
    # The fallback arm binds a parameter: at `bytes` its view builds the
    # owned value the slot holds.
    if c:
        best = xs[0]
    else:
        best = z
    return best


def capture_first[T](xs: list[T]) -> Callable[[], T]:
    # The escaping closure outlives the function: `best` refers to the
    # element, not to a slot of the function's, and the closure copies it.
    best = xs[0]  # tpyc: ok
    return lambda: best  # tpyc: warning(/may keep its own copy of 'best'/)


def capture_nested[T](xs: list[T]) -> Callable[[], T]:
    def inner() -> Callable[[], T]:
        # The same inside a nested def.
        best = xs[0]  # tpyc: ok
        return lambda: best  # tpyc: warning(/may keep its own copy of 'best'/)
    return inner()


def capture_reassign[T](xs: list[T]) -> Callable[[], T]:
    # A rebound local is a pointer to the element, which the closure reads
    # when called (BUGS.md#open-result-slot-escaping-capture).
    best = xs[1]
    best = xs[0]
    # The closure copies the element the pointer names into storage it
    # owns at `T = Own[X]`: that copy is warned too.
    return lambda: best  # tpyc: warning(/may keep its own copy of 'best'/) warning(/may copy T into owned storage/)


def capture_branch[T](xs: list[T], c: bool) -> Callable[[], T]:
    if c:
        best = xs[0]
    else:
        best = xs[1]
    # The hoisted local is a pointer too: the same copy as the rebind.
    return lambda: best  # tpyc: warning(/may keep its own copy of 'best'/) warning(/may copy T into owned storage/)


def rebind_from_local[T](xs: list[T]) -> T:
    best = xs[0]
    best2 = xs[1]
    # A rebind from another element local binds what that local names, as
    # the declaration `c = best2` would.
    best = best2  # tpyc: ok
    return best


def rebind_then_replace[T](xs: list[T], z: T) -> T:
    best = xs[0]
    best2 = xs[1]
    best = best2
    # At a value `T` the rebind took a snapshot the store does not reach.
    # Right: at a reference `T` the store copies `z` into the list where
    # CPython shares it (BUGS.md#generic-elem-alias-overwrite-unwarned).
    xs[1] = z  # tpyc: warning(/may copy T into container/)
    return best


def decl_from_local[T](xs: list[T], z: T) -> T:
    best2 = xs[1]
    # The declaration twin of the rebind: a snapshot at a value `T` too.
    c = best2  # tpyc: ok
    # Right: at a reference `T` the store copies `z` into the list where
    # CPython shares it.
    xs[1] = z  # tpyc: warning(/may copy T into container/)
    return c


def capture_def[T](xs: list[T]) -> Callable[[], None]:
    # An escaping nested def copies the element local, as a lambda does
    # (BUGS.md#nested-def-open-t-capture-return-refused: not at `-> T`).
    best = xs[0]  # tpyc: ok

    def show() -> None:  # tpyc: warning(/may keep its own copy of local 'best'/)
        print("generic capture def", best)
    return show


def rebind_from_local_ro[T](xs: readonly[list[T]]) -> int32:
    best = xs[0]
    best2 = xs[1]
    best = best2  # tpyc: ok
    return len(xs)


class Cell[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v


def cell_ptr[T](c: Cell[T]) -> Ptr[Cell[T]]:
    return c


def cell_value[T](c: Cell[T]) -> T:
    # A member read through a pointer returns at a bare `T`; only its
    # declaration is refused (error_generic_ptr_member_decl).
    return cell_ptr(c).v  # tpyc: ok


class Box[T]:
    items: list[T]

    def __init__(self, a: Own[T], b: Own[T]) -> None:
        self.items = [a, b]

    def swap_first(self, z: Own[T]) -> Own[T]:
        best = self.items[0]  # tpyc: ok
        self.items[0] = z
        # Right: at a reference `T` the alias of the replaced element is
        # copied into the owned result.
        return best  # tpyc: warning(/may copy T into owned storage/)

    def touch(self, f: Callable[[T], None]) -> None:
        best = self.items[1]  # tpyc: ok
        f(best)


def bump(a: A) -> None:
    a.n += 40


def main() -> None:
    vals = [1, 2]
    print("generic fn value", first_then_replace(vals, 9), vals[0])
    recs = [A(1), A(2)]
    touch_first(recs, bump)
    print("generic fn ref", recs[0].n)
    bvals = [1, 2]
    print("generic branch value", branch_then_replace(bvals, True, 9),
          bvals[0])
    tvals = [1, 2]
    print("generic try value", try_then_replace(tvals, 9), tvals[0])
    brecs = [A(1), A(2)]
    branch_touch(brecs, False, bump)
    print("generic branch ref", brecs[1].n)
    b = Box(1, 2)
    print("generic method value", b.swap_first(5), b.items[0])
    rb = Box(A(3), A(4))
    rb.touch(bump)
    print("generic method ref", rb.items[1].n)
    fvals = [1, 2]
    print("generic for else value", for_else_then_replace(fvals, 9), fvals[0])
    wvals = [1, 2]
    print("generic while else value", while_else_then_replace(wvals, 9),
          wvals[0])
    trecs = [A(1), A(2)]
    try_touch(trecs, bump)
    print("generic try ref", trecs[0].n)
    a, b2 = A(1), A(2)
    # The bound pointer is the old element's value, not the list slot.
    ptrs: list[Ptr[A]] = []
    bptrs: list[Ptr[A]] = []
    ptrs.append(aptr(a))
    ptrs.append(aptr(b2))
    bptrs.append(aptr(a))
    bptrs.append(aptr(b2))
    print("generic ptr value", first_then_replace(ptrs, aptr(b2)).n,
          branch_then_replace(bptrs, True, aptr(b2)).n)
    print("generic bytes", pick([b"alpha"], b"gamma", False),
          pick([b"alpha"], b"gamma", True))
    print("generic str", pick(["alpha"], "gamma", False))
    cvals = [5, 6]
    f = capture_first(cvals)
    # Written after the closure is made: it keeps the old value.
    cvals[0] = 50
    nvals = [7, 8]
    g = capture_nested(nvals)
    nvals[0] = 70
    print("generic capture", f(), g(), capture_reassign([3, 4])(),
          capture_branch([11, 22], False)())
    rr = [A(1), A(2)]
    rebind_from_local(rr).n += 100
    print("generic rebind local", rebind_from_local([1, 2]), rr[1].n,
          rebind_from_local_ro(rr))
    print("generic rebind replace", rebind_then_replace([1, 2], 99),
          decl_from_local([1, 2], 99))
    dvals = [5, 6]
    show = capture_def(dvals)
    dvals[0] = 50
    show()
    rc = Cell(A(5))
    cell_value(rc).n += 1
    print("generic cell value", cell_value(Cell(3)), rc.v.n)
