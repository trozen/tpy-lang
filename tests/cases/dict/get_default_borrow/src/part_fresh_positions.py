# A fresh write of a generic `V | None` local at further positions and type
# arguments: each takes the value at a value V and points into the write's own
# storage at a class V.
from typing import Callable
from tpy import copy, int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class C:
    def __init__(self, s: str) -> None:
        self.s = s


# method body
class Box[V]:
    def __init__(self, d: dict[str, V | None]) -> None:
        self.d = d  # tpyc: warning(/copies dict\[str, V \| None\] into field/)

    def look(self, k: str, fk: str) -> bool:
        dflt = self.d[fk]
        m: V | None = None
        if k != "":
            m = self.d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
        return m is None


# loop body: each pass takes storage of its own
def in_loop[V](d: dict[str, V | None], ks: list[str], fk: str) -> int32:
    dflt = d[fk]
    m: V | None = None
    n = 0
    for k in ks:
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
        if m is None:
            n += 1
    return n


# a loop's empty result keeps what an earlier pass stored, which `prev`
# still points at
def loop_alias[V](d: dict[str, V | None], ks: list[str], dflt: V | None,
                  rd: Callable[[V], str]) -> str:
    prev: V | None = None
    m: V | None = None
    out = ""
    for k in ks:
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
        if prev is not None:
            out = rd(prev)
        prev = m
    return out


# the body of a nested def called in place
def in_closure[V](d: dict[str, V | None], k: str, fk: str) -> bool:
    dflt = d[fk]

    def inner() -> bool:
        m: V | None = None
        if k != "":
            m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
        return m is None
    return inner()


# match arm
def in_match[V](d: dict[str, V | None], k: str, fk: str) -> bool:
    dflt = d[fk]
    m: V | None = None
    match k:
        case "a":
            m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
        case _:
            pass
    return m is None


# try / finally body
def in_try[V](d: dict[str, V | None], k: str, fk: str) -> bool:
    dflt = d[fk]
    m: V | None = None
    try:
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    finally:
        print("fresh_try finally")
    return m is None


# copy() at an owning value V (str, int) and at a readonly class argument
def copied[V](x: V, c: bool) -> bool:
    m: V | None = None
    if c:
        m = copy(x)  # tpyc: ok
    return m is None


def use_readonly(r: readonly[P]) -> None:
    print("fresh_readonly", copied(r, True), copied(r, False))


def rd(c: C) -> str:
    return c.s


def main() -> None:
    po: dict[str, P | None] = {"a": P(4), "n": None}
    c: dict[str, int32 | None] = {"a": 1, "n": None}
    print("fresh_method", Box[P](po).look("a", "n"), Box[P](po).look("z", "n"),
          Box[int32](c).look("a", "n"))
    print("fresh_loop", in_loop(po, ["a", "z", "n"], "n"), in_loop(c, ["a", "z"], "n"))
    dd: dict[str, C | None] = {"a": C("a long string beyond the small buffer"),
                               "b": None}
    print("fresh_loop_alias", loop_alias(dd, ["a", "b"], None, rd))
    print("fresh_closure", in_closure(po, "a", "n"), in_closure(c, "z", "n"))
    print("fresh_match", in_match(po, "a", "n"), in_match(c, "z", "n"))
    t1 = in_try(po, "a", "n")
    t2 = in_try(c, "z", "n")
    print("fresh_try", t1, t2)
    s: dict[str, str | None] = {"a": "x", "n": None}
    b: dict[str, int | None] = {"a": 10 ** 30, "n": None}
    print("fresh_scalar", Box[str](s).look("a", "n"), Box[int](b).look("z", "n"),
          copied("hi", True), copied(10 ** 30, False))
    use_readonly(P(3))
