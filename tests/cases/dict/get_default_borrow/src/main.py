# dict.get(key, default) over reference-type values hands back the stored
# value or the default ITSELF (CPython aliases both); a temporary default is
# read in place and copied only where a binding holds it (warned there). An
# owned element slot (tuple, literal, comprehension, an empty container's
# first store) holds a warned copy.
import asyncio
from tpy import copy, int32, nocopy, readonly
from fixtures import P, Q, W
from part_frames import co, gen, owned_empty_gen, owned_gen, ro_co, ro_gen
from part_generic import generic_opt_use, generic_use
from part_owned import (bound_then_stored, owned_elements, owned_empty,
                        owned_list_values, owned_optional, owned_set,
                        reseated_tuple, ro_copy)
import part_generic_branch
import part_fresh_positions
import part_generic_fresh
import part_fresh_scope


# free function: a hit borrows the stored value, a miss the default
def hit_miss() -> None:
    d = {"a": P(1)}
    fb = P(9)
    m = d.get("a", fb)  # tpyc: ok
    m.n += 1
    q = d.get("zz", fb)  # tpyc: ok
    q.n += 1
    print("hit_miss", d["a"].n, fb.n)


# readonly receiver: the result is read-only (`const P&`)
def ro(d: readonly[dict[str, P]], fb: P) -> int32:
    r = d.get("a", fb)  # tpyc: ok type(/readonly/)
    return r.n


# temporary default: read in place silently; a local holding it is a copy
# (warned), read only here since CPython would alias the stored value
def temp_default() -> None:
    d = {"a": P(1)}
    print("temp", d.get("zz", P(5)).n)  # tpyc: ok
    m = d.get("a", P(5))  # tpyc: warning(/copies P into local 'm'/)
    print("temp_bound", m.n)
    # two gets over one dict in one statement: a container's element is not
    # an iterator step, so the second call does not invalidate the first
    t = (d.get("a", P(6)).n, d.get("zz", P(7)).n)  # tpyc: ok
    print("temp_twice", t[0], t[1])


class H:
    d: dict[str, P]
    fb: P

    def __init__(self) -> None:
        self.d = {"k": P(3)}
        self.fb = P(7)

    # method: the receiver's field lends
    def bump(self) -> None:
        v = self.d.get("k", self.fb)  # tpyc: ok
        v.n += 1


# comprehension: read in place per element
def comp(d: dict[str, P], fb: P) -> None:
    print("comp", [d.get(k, fb).n for k in ["a", "zz"]])  # tpyc: ok


# a borrow hoisted across if/else and try/finally: mutable, as at one site
def branches(d: dict[str, P], fb: P, c: bool) -> None:
    if c:
        m = d.get("a", fb)  # tpyc: ok
    else:
        m = d.get("zz", fb)  # tpyc: ok
    m.n += 1
    try:
        t = d.get("zz", fb)  # tpyc: ok
        t.n += 10
    finally:
        print("branches", d["a"].n, fb.n)


# copy() acknowledges the copy: silent, and writes stay off the dict
def explicit_copy(d: dict[str, P], fb: P) -> None:
    c = copy(d.get("a", fb))  # tpyc: ok
    c.n += 100
    print("copy", c.n, d["a"].n)


# a derived default at a base-typed dict is the default itself
def derived_default(d: dict[str, P]) -> None:
    q = Q(4)
    m = d.get("zz", q)  # tpyc: ok
    m.n += 1
    print("derived", q.n)


# return position: the result borrows the dict and the default
def ret(d: dict[str, P], k: str, dflt: P) -> P:
    return d.get(k, dflt)  # tpyc: ok


# field store copies, warned (as the free form does); read only here,
# since CPython would alias the stored value
class Holder:
    def __init__(self, p: P) -> None:
        self.p = p  # tpyc: warning(/copies P into field/)


def field_store(d: dict[str, P], fb: P) -> None:
    h = Holder(P(0))
    h.p = d.get("a", fb)  # tpyc: warning(/copies P into field/)
    print("field", h.p.n)


# list values: the stored list or the default list itself
def list_values() -> None:
    d: dict[str, list[int32]] = {"a": [1]}
    fb: list[int32] = []
    d.get("a", fb).append(2)  # tpyc: ok
    d.get("zz", fb).append(3)  # tpyc: ok
    print("list", len(d["a"]), len(fb))


# value and str values: unchanged by-value results
def values() -> None:
    c = {"a": 1}
    print("value", c.get("a", 7), c.get("z", 7))  # tpyc: ok
    s = {"a": "x"}
    print("str", s.get("a", "zz"), s.get("z", "zz"))  # tpyc: ok
    # a bound value result is the caller's own: a later write stays off c
    n = c.get("a", 7)  # tpyc: ok
    n += 1
    print("value_bound", n, c["a"])


# walrus: the bound name is the stored value (hit) or the default (miss)
def walrus(d: dict[str, P], fb: P) -> None:
    if (w := d.get("a", fb)).n > 0:  # tpyc: ok
        w.n += 1
    if (u := d.get("zz", fb)).n > 0:  # tpyc: ok
        u.n += 1
    print("walrus", d["a"].n, fb.n)


# try/finally hoist of a HIT: the stored value itself
def try_hit(d: dict[str, P], fb: P) -> None:
    try:
        t = d.get("a", fb)  # tpyc: ok
        t.n += 1
    finally:
        print("try_hit", d["a"].n)


# readonly receiver at the hoists and in frames: the result stays read-only;
# the hoists only read (the mutable `branches` section observes the alias),
# the generator observes a write the caller makes between two steps
def ro_branches(d: readonly[dict[str, P]], fb: P, c: bool) -> int32:
    if c:
        m = d.get("a", fb)  # tpyc: type(/readonly/)
    else:
        m = d.get("zz", fb)  # tpyc: type(/readonly/)
    try:
        t = d.get("zz", fb)  # tpyc: type(/readonly/)
    finally:
        pass
    return m.n + t.n


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class R:
    c: C

    def __init__(self, n: int32) -> None:
        self.c = C(n)


# a class field read off the result: the stored value's field itself
def field_hop(d: dict[str, R], fb: R) -> None:
    x = d.get("a", fb).c  # tpyc: ok
    x.n += 1
    y = d.get("zz", fb).c  # tpyc: ok
    y.n += 1
    print("field_hop", d["a"].c.n, fb.c.n)


def main() -> None:
    hit_miss()
    d = {"a": P(1)}
    fb = P(9)
    print("ro", ro(d, fb))
    temp_default()
    h = H()
    h.bump()
    print("method", h.d["k"].n)
    steps: list[int32] = []
    for x in gen(d, fb):
        steps.append(x)
    print("gen", steps[0], steps[1], d["a"].n, fb.n)
    print("async", asyncio.run(co(d, fb)), d["a"].n, fb.n)
    comp(d, fb)
    branches(d, fb, True)
    branches(d, fb, False)
    explicit_copy(d, fb)
    derived_default(d)
    r1 = ret(d, "a", fb)
    r1.n += 1
    r2 = ret(d, "zz", fb)
    r2.n += 1
    print("ret", d["a"].n, fb.n)
    field_store(d, fb)
    list_values()
    generic_use(d, fb)
    generic_opt_use()
    values()
    walrus(d, fb)
    try_hit(d, fb)
    print("ro_branches", ro_branches(d, fb, True), ro_branches(d, fb, False))
    ro_steps: list[int32] = []
    for step in ro_gen(d, fb):
        ro_steps.append(step)
        d["a"].n += 1
    print("ro_gen", ro_steps[0], ro_steps[1], ro_steps[2])
    print("ro_co", asyncio.run(ro_co(d, fb)))
    rd = {"a": R(1)}
    rf = R(2)
    field_hop(rd, rf)
    owned_elements(d, fb)
    owned_list_values()
    owned_optional(d, fb)
    reseated_tuple(d, fb)
    owned_set()
    for n in owned_gen(d, fb):
        print("own_gen", n)
    wd = {"a": W(1)}
    owned_empty(d, fb, wd)
    bound_then_stored(d)
    for n in owned_empty_gen(wd):
        print("own_empty_gen", n)
    ro_copy(d, fb)
    default_in_place()
    part_generic_branch.main()
    part_generic_fresh.main()
    part_fresh_positions.main()
    part_fresh_scope.main()


@nocopy
class N:
    def __init__(self, n: int32, log: list[str]) -> None:
        log.append("mk " + str(n))
        self.n = n


def logged(log: list[str]) -> int32:
    log.append("f")
    return 0


# a constructor default of `pop` / `get` is handed over where it is written:
# moved, never copied (N is @nocopy), and built after the operands before it
def default_in_place() -> None:
    log: list[str] = []
    d = {"a": N(1, log)}
    print("in_place", d.pop("zz", N(5, log)).n, d.get("zz", N(6, log)).n)  # tpyc: ok
    print("in_place", logged(log), d.get("zz", N(2, log)).n, log)  # tpyc: ok


main()
