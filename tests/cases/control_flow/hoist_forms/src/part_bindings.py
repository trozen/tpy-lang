# Hoist forms of binding statements: a record or list unpack target, a
# walrus, a lending `with` target (a native manager kept for it, in a
# function, a method, a try/finally and a generator), a typed lambda (in if,
# match, try/except and while blocks) and a named function.
from typing import Callable, Iterator
from tpy import int32
from fixtures import P, make_dict, make_list, make_mixed, make_pair, make_set


def unpack_forms(c: bool) -> None:
    # unpack in if arms: each owned element moves into its own slot
    if c:
        x, y = make_pair(1)  # tpyc: ok
    else:
        x, y = make_pair(5)
    keep = x
    x.v += 100
    print("unpack arms", keep.v, y.v)
    # loop: the single binding fills the owning optional; an alias sees a
    # later write
    for i in range(3):
        z, k = make_mixed(i)  # tpyc: ok
    kz = z
    z.v += 50
    print("unpack loop", kz.v, k)
    # straight-line rebind of a record local by an unpack
    w = P(0)
    old = w
    w, k = make_mixed(7)  # tpyc: ok
    w.v += 1
    print("unpack rebind", w.v, old.v)
    # a repeated target over an existing alias: each element fills a slot of
    # its own, the last one wins, the alias keeps the first object
    r = P(0)
    old = r
    r, r = make_pair(5)  # tpyc: ok
    r.v += 1
    print("unpack repeat", r.v, old.v)
    # an existing list local takes an owned list element as a fresh
    # assignment would; the old list stays with its alias
    xs: list[int32] = [1]
    old_xs = xs
    xs, n = make_list(3)  # tpyc: ok
    xs.append(n)
    print("unpack list", xs, old_xs)
    # the same for an existing dict local
    d: dict[int32, int32] = {1: 2}
    old_d = d
    d, n = make_dict(3)  # tpyc: ok
    d[2] = n
    print("unpack dict", d, old_d)
    # the same for an existing set local
    st: set[int32] = {1}
    old_st = st
    st, n = make_set(3)  # tpyc: ok
    st.add(n)
    print("unpack set", 1 in old_st, 3 in st, 4 in st, 1 in st)


def walrus_forms() -> None:
    # a walrus binding a fresh record in a loop, read after it; an alias sees
    # a later write
    for i in range(3):
        if (w := P(i)).v >= 0:  # tpyc: ok
            pass
    kw = w
    w.v += 40
    print("walrus loop", kw.v)


def with_forms(c: bool) -> None:
    # a lent target in arms: the file object outlives its block
    with open("hoist_forms.txt", "w") as wf:
        wf.write("line\n")
    if c:
        with open("hoist_forms.txt") as f:  # tpyc: ok
            pass
    else:
        with open("hoist_forms.txt") as f:
            pass
    f.close()
    print("with open", "closed")
    # a lent target in a loop: the last pass's file object outlives it
    for i in range(2):
        with open("hoist_forms.txt") as g:  # tpyc: ok
            pass
    g.close()
    print("with open loop", "closed")


class WithOwner:
    def run(self, c: bool) -> None:
        # method: the native manager is kept for the target read after
        if c:
            with open("hoist_forms.txt") as f:  # tpyc: ok
                pass
        else:
            with open("hoist_forms.txt") as f:
                pass
        f.close()
        print("with open method", "closed")


def with_try() -> None:
    try:
        # try/finally: the same, out of the try body
        with open("hoist_forms.txt") as f:  # tpyc: ok
            pass
    finally:
        print("with open try finally")
    f.close()
    print("with open try", "closed")


def with_gen(c: bool) -> Iterator[int32]:
    # generator: the target and its manager are frame fields
    if c:
        with open("hoist_forms.txt") as f:  # tpyc: ok
            pass
    else:
        with open("hoist_forms.txt") as f:
            pass
    f.close()
    yield 1


def add_one(v: int32) -> int32:
    return v + 1


def triple(v: int32) -> int32:
    return v * 3


def named_functions(c: bool) -> None:
    # a named function bound in both arms, as a typed lambda is
    if c:
        f: Callable[[int32], int32] = add_one  # tpyc: ok
    else:
        f: Callable[[int32], int32] = triple
    print("named function arms", f(2))


def lambda_late(c: bool) -> None:
    k = 5
    # a typed lambda in arms whose captured local is reassigned after the
    # last call: warned as the straight-line closure is
    if c:
        f: Callable[[int32], int32] = lambda v: v + k  # tpyc: warning(/'k' is reassigned after the closure/)
    else:
        f: Callable[[int32], int32] = lambda v: v * k  # tpyc: warning(/'k' is reassigned after the closure/)
    # called only before the reassignment: a later call diverges from CPython
    # (the warned difference), which output.txt cannot pin
    print("lambda late", f(1))
    k = 100
    print("lambda late k", k)


def lambda_forms(c: bool) -> None:
    k = 5
    # a typed lambda bound in both arms
    if c:
        f: Callable[[int32], int32] = lambda v: v + 1  # tpyc: ok
    else:
        f: Callable[[int32], int32] = lambda v: v + k
    print("lambda arms", f(1))
    for i in range(3):
        g: Callable[[int32], int32] = lambda v: v * 2  # tpyc: ok
    print("lambda loop", g(4))


def lambda_blocks(c: bool, k: int32) -> None:
    # match arms
    match k:
        case 1:
            f: Callable[[int32], int32] = lambda v: v + 1  # tpyc: ok
        case _:
            f: Callable[[int32], int32] = lambda v: v + 3
    print("lambda match", f(1))
    # try body and handler
    try:
        g: Callable[[int32], int32] = lambda v: v + 10  # tpyc: ok
        if c:
            raise ValueError("x")
    except ValueError:
        g = lambda v: v + 20
    print("lambda try", g(1))
    # while body
    n = 0
    while n < 2:
        h: Callable[[int32], int32] = lambda v: v * 3  # tpyc: ok
        n += 1
    print("lambda while", h(2))


def main(c: bool) -> None:
    unpack_forms(c)
    walrus_forms()
    with_forms(c)
    WithOwner().run(c)
    with_try()
    for v in with_gen(c):
        print("with open gen", v)
    lambda_forms(c)
    lambda_blocks(c, 1 if c else 2)
    lambda_late(c)
    named_functions(c)
