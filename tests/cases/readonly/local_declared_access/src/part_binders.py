# Every binder of a declared readonly local, in a function, a method and a
# constructor; the typing spelling at a parameter and a sibling arm.
from typing import Optional

from tpy import int32, readonly

from fixtures import A


class Mgr:
    a: A

    def __init__(self, n: int32) -> None:
        self.a = A(n)

    def __enter__(self) -> readonly[A]:
        return self.a

    def __exit__(self, t: None, v: None, tb: None) -> None:
        pass


class Holder:
    m: A

    def __init__(self, ro: readonly[A], n: int32) -> None:
        # constructor: the readonly argument, then the new field.
        self.m = A(n)
        p: readonly[A] = ro  # tpyc: ok
        p = self.m  # tpyc: ok
        self.m.n += 1
        print("ctor", p.n)

    def pick(self, ro: readonly[A], c: bool) -> int32:
        # method: the field or the readonly argument into one slot.
        r: readonly[A] = self.m
        if c:
            r = ro  # tpyc: ok
        self.m.n += 1
        return r.n


def rebind(ro: readonly[A], m: A) -> None:
    # rebind: readonly, then mutable, into the declared slot.
    p: readonly[A] | None = ro
    p = m  # tpyc: ok
    m.n += 1
    print("rebind", p.n if p is not None else -1)


def walrus(ro: readonly[A], owner: A) -> None:
    # walrus: a readonly value rebinds the declared local (`owner` is the
    # object `ro` lends).
    p: readonly[A] | None = owner
    print("walrus", (p := ro).n)  # tpyc: ok
    owner.n += 1
    print("walrus", p.n if p is not None else -1)


def unpack(ro: readonly[A], owner: A) -> None:
    # unpack: a tuple's readonly element into the declared local.
    p: readonly[A] | None = owner
    p, k = ro, 1  # tpyc: ok
    owner.n += 1
    print("unpack", p.n if p is not None else -1, k)


def tuple_name_unpack(rt: readonly[tuple[A, int32]], owner: A) -> None:
    # tuple-name unpack: a readonly tuple's element into the declared local
    # (`rt` holds `owner`).
    p: readonly[A] = owner
    k = 0
    p, k = rt  # tpyc: ok
    owner.n += 1
    print("tuple_unpack", p.n, k)


def for_unpack(ts: list[tuple[A, int32]],
               rts: readonly[list[tuple[A, int32]]]) -> None:
    # for-unpack: loop heads over a mutable and a readonly list binding the
    # declared local (`rts` is `ts` lent readonly).
    p: readonly[A] | None = None
    for p, k in ts:  # tpyc: ok
        ts[0][0].n += k
    print("for_unpack", p.n if p is not None else -1)
    for p, k in rts:  # tpyc: ok
        ts[0][0].n += k
    print("for_unpack", p.n if p is not None else -1)


def match_capture(ro: readonly[A], m: A, c: bool) -> None:
    # match: a readonly Optional captured under a fresh name, then bound to
    # the local a sibling arm declares readonly (a capture cannot bind it).
    src: readonly[A] | None = ro
    if c:
        match src:
            case q:
                p = q  # tpyc: ok
    else:
        p: readonly[A] | None = m
    m.n += 1
    print("match_capture", p.n if p is not None else -1)


def with_as(ro: readonly[A]) -> None:
    # with-as: `__enter__` lends readonly, the local is declared so.
    p: readonly[A] = ro
    mgr = Mgr(8)
    with mgr as p:  # tpyc: ok
        mgr.a.n += 1
        print("with", p.n)


def opt_param(p: Optional[readonly[A]]) -> int32:
    # a parameter in the typing spelling takes what the local does.
    return p.n if p is not None else -1


def opt_param_args(ro: readonly[A], m: A) -> None:
    q: readonly[A] | None = ro
    print("opt_param", opt_param(q), opt_param(ro), opt_param(m),  # tpyc: ok
          opt_param(None))


def sibling_spellings(ro: readonly[A], m: A, c: bool) -> None:
    # sibling arms declare the local in the two readonly Optional spellings.
    if c:
        p: readonly[A] | None = ro  # tpyc: ok
    else:
        p: Optional[readonly[A]] = m  # tpyc: ok
    m.n += 1
    print("sibling_spellings", p.n if p is not None else -1)


def main() -> None:
    ro = A(5)
    m = A(6)
    rebind(ro, m)
    walrus(ro, ro)
    unpack(ro, ro)
    tuple_name_unpack((m, 2), m)
    ts = [(A(1), 10)]
    for_unpack(ts, ts)
    with_as(ro)
    match_capture(ro, m, True)
    match_capture(ro, m, False)
    opt_param_args(ro, m)
    sibling_spellings(ro, m, True)
    sibling_spellings(ro, m, False)
    h = Holder(ro, 9)
    print("method", h.pick(ro, False), h.pick(ro, True))
