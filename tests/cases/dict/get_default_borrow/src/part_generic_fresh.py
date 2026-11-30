# A fresh value written to a generic `V | None` local, at int32 / bool and a
# class P; d.get and field results are a warned copy at P, so they only read.
from typing import Callable
from tpy import Own, copy, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder[V]:
    val: V | None

    def __init__(self, v: V | None) -> None:
        self.val = v  # tpyc: warning(/may copy V \| None into field/)


# reassignment after a None declaration
def after_none[V](d: dict[str, V | None], k: str, fk: str,
                  read: Callable[[V], int32]) -> int32:
    dflt = d[fk]
    m: V | None = None
    if k != "":
        # the fresh result replaces None
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    if m is None:
        return -1
    return read(m)


# copy() of a V: a payload of its own, so a write through it stays off `x`
def copied[V](x: V, c: bool, bump: Callable[[V], None],
              read: Callable[[V], int32]) -> int32:
    m: V | None = None
    if c:
        m = copy(x)  # tpyc: ok
    if m is None:
        return -1
    bump(m)
    return read(m)


# a rebinding walrus in an if head
def walrus[V](d: dict[str, V | None], k: str, fk: str,
              read: Callable[[V], int32]) -> int32:
    dflt = d[fk]
    m: V | None = None
    if (m := d.get(k, dflt)) is not None:  # tpyc: warning(/may copy V \| None into local 'm'/)
        return read(m)
    return -1


# a field of a temporary, as a reassignment and as the first declaration
def field_reassign[V](o: V | None, c: bool, read: Callable[[V], int32]) -> int32:
    m: V | None = None
    if c:
        m = Holder[V](o).val  # tpyc: ok
    if m is None:
        return -1
    return read(m)


def field_first[V](o: V | None, read: Callable[[V], int32]) -> int32:
    m = Holder[V](o).val  # tpyc: ok
    if m is None:
        return -1
    return read(m)


# a first declaration from a fresh value, then a reassignment from another
# `V | None` local: one form takes both writes; the second aliases the
# dict's entry at P, so a write through it reaches the dict
def mix[V](d: dict[str, V | None], k: str, fk: str, bump: Callable[[V], None],
           read: Callable[[V], int32]) -> int32:
    dflt = d[fk]
    m = d.get("q", dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    if k == "":
        m = dflt  # tpyc: ok
        if m is not None:
            bump(m)
    if m is None:
        return -1
    return read(m)


# a first declaration a lambda run inside the body reads
def lam[V](d: dict[str, V | None], k: str) -> bool:
    m = d.get(k, None)  # tpyc: warning(/may copy V \| None into local 'm'/)
    # the closure holds its own copy of the binding, as the `P | None` twin's
    # does, where CPython's would see a later rebinding of `m`
    f: Callable[[], bool] = lambda: m is None  # tpyc: warning(/lambda at line/)
    return f()


# a reassignment from a dict over V lending its entry or the default
def lent[V](d: dict[str, V], k: str, dflt: V, read: Callable[[V], int32]) -> int32:
    m: V | None = None
    m = d.get(k, dflt)  # tpyc: warning(/may copy V into local 'm'/)
    return -1 if m is None else read(m)


# a loop's reassignment whose default is the local's own value (the slot's
# payload at a class V); a long string shows a payload read after it is gone
def walk[V](d: dict[str, V], x: V, keys: list[str], out: list[V]) -> None:
    m: V | None = None
    m = d.get("q", x)  # tpyc: warning(/may copy V into local 'm'/)
    for k in keys:
        if m is not None:
            m = d.get(k, m)  # tpyc: warning(/may copy V/)
            out.append(m)  # tpyc: warning(/may copy V/)


def mk_own[V](x: V) -> Own[V | None]:
    return copy(x)


# a mutable first declaration from an `Own[V | None]` call owns the result:
# a write through it stays off `x`
def own_call[V](x: V, bump: Callable[[V], None],
                read: Callable[[V], int32]) -> int32:
    m = mk_own(x)  # tpyc: ok
    if m is None:
        return -1
    bump(m)
    return read(m)


def read_i(v: int32) -> int32:
    return v


def read_b(v: bool) -> int32:
    return 1 if v else 0


def read_p(p: P) -> int32:
    return p.n


def bump_i(v: int32) -> None:
    pass


def bump_b(v: bool) -> None:
    pass


def bump_p(p: P) -> None:
    p.n += 10


def entry_i(c: dict[str, int32 | None], k: str) -> int32:
    e = c[k]
    return -1 if e is None else e


def entry_n(po: dict[str, P | None], k: str) -> int32:
    e = po[k]
    return -1 if e is None else e.n


def main() -> None:
    c: dict[str, int32 | None] = {"a": 1, "n": None, "s": 7}
    cb: dict[str, bool | None] = {"a": False, "n": None, "s": True}
    po: dict[str, P | None] = {"a": P(4), "n": None, "s": P(6)}
    print("fresh_after_none int", after_none(c, "a", "n", read_i),
          after_none(c, "z", "s", read_i), after_none(c, "", "s", read_i))
    print("fresh_after_none bool", after_none(cb, "a", "s", read_b),
          after_none(cb, "z", "n", read_b), after_none(cb, "z", "s", read_b))
    print("fresh_after_none P", after_none(po, "a", "n", read_p),
          after_none(po, "z", "s", read_p), after_none(po, "z", "n", read_p))
    x = P(3)
    print("fresh_copy int", copied(5, True, bump_i, read_i),
          copied(5, False, bump_i, read_i))
    print("fresh_copy bool", copied(False, True, bump_b, read_b),
          copied(False, False, bump_b, read_b))
    print("fresh_copy P", copied(x, True, bump_p, read_p), x.n,
          copied(x, False, bump_p, read_p))
    print("fresh_own_call int", own_call(5, bump_i, read_i))
    print("fresh_own_call P", own_call(x, bump_p, read_p), x.n)
    print("fresh_walrus int", walrus(c, "a", "n", read_i),
          walrus(c, "z", "s", read_i), walrus(c, "z", "n", read_i))
    print("fresh_walrus P", walrus(po, "a", "n", read_p),
          walrus(po, "z", "s", read_p), walrus(po, "z", "n", read_p))
    one: int32 | None = 1
    no_i: int32 | None = None
    p4: P | None = P(4)
    no_p: P | None = None
    print("fresh_field int", field_reassign(one, True, read_i),
          field_reassign(no_i, True, read_i), field_reassign(one, False, read_i),
          field_first(one, read_i), field_first(no_i, read_i))
    print("fresh_field P", field_reassign(p4, True, read_p),
          field_reassign(no_p, True, read_p), field_reassign(p4, False, read_p),
          field_first(p4, read_p), field_first(no_p, read_p))
    print("fresh_mix int", mix(c, "a", "n", bump_i, read_i),
          mix(c, "", "s", bump_i, read_i), entry_i(c, "s"))
    print("fresh_mix P", mix(po, "a", "n", bump_p, read_p),
          mix(po, "", "s", bump_p, read_p), entry_n(po, "s"))
    print("fresh_lambda int", lam(c, "a"), lam(c, "n"))
    print("fresh_lambda bool", lam(cb, "a"), lam(cb, "n"))
    print("fresh_lambda P", lam(po, "a"), lam(po, "n"))
    print("fresh_lent int", lent({"a": 2}, "a", 5, read_i),
          lent({"a": 2}, "z", 5, read_i))
    print("fresh_lent bool", lent({"a": False}, "a", True, read_b),
          lent({"a": False}, "z", True, read_b))
    print("fresh_lent P", lent({"a": P(4)}, "a", P(1), read_p),
          lent({"a": P(4)}, "z", P(1), read_p))
    ws: list[str] = []
    walk({"a": "one beyond the small string buffer"},
         "four beyond the small string buffer", ["z", "a", "z"], ws)
    print("fresh_self str", ws[0], "|", ws[1], "|", ws[2])
    wh: list[Holder[str]] = []
    walk({"a": Holder[str]("one beyond the small string buffer")},
         Holder[str]("four beyond the small string buffer"), ["z", "a", "z"], wh)
    print("fresh_self Holder", wh[0].val, "|", wh[1].val, "|", wh[2].val)
