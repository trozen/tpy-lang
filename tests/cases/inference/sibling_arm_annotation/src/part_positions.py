# sibling_arm_annotation: the binder forms beside a sibling arm's annotation
# -- method, constructor, walrus (statement, for header, comprehension),
# with-as, non-loop unpack, unpack head, scalar head.
from tpy import int32, int64
from fixtures import A


class Meter:
    level: float

    def __init__(self, c: bool) -> None:
        # constructor: the store converts into the declared float.
        if c:
            v = 3  # tpyc: type(float)
        else:
            v: float = 0.5
        self.level = v / 2

    def bump(self, c: bool) -> float:
        # method: the same, the annotated arm second.
        if c:
            w = 5  # tpyc: type(float)
        else:
            w: float = 0.5
        return w / 2


class Ctx:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> "Ctx":
        return self

    def __exit__(self, et, ev, tb) -> None:
        pass


def walrus_stmt(c: bool) -> None:
    # walrus: it stores into the declared float like a plain store.
    if c:
        big = (x := 7) > 5  # tpyc: ok
    else:
        x: float = 0.5
        big = False
    print("walrus", x / 2, big)


def walrus_for_header(c: bool) -> None:
    # walrus in a for header stores into the declared int64.
    if c:
        for i in range(n := 2):  # tpyc: type(int64)
            print("walrus_for", i)
    else:
        n: int64 = 5
    print("walrus_for", n)


def comprehension_walrus(c: bool) -> None:
    # comprehension walrus binds the enclosing body's declared local.
    if c:
        sq = [n for n in [1, 2, 3] if (last := n * 2) > 0]
        print("comp", sq, last / 4)
    else:
        last: float = 0.5
        print("comp", last)


def with_as(c: bool, src: Ctx) -> None:
    # with-as binds the declared record local to the entered object, which
    # is mutated through it after the join.
    if c:
        with src as d:  # tpyc: ok
            d.n += 1
    else:
        d: Ctx = Ctx(0)
    d.n += 5
    print("with", src.n, d.n)


def unpack_plain(c: bool) -> None:
    # a non-loop unpack declares the local, then stores into it.
    if c:
        u, tag = 9, "u"
    else:
        u: float = 0.5
        tag = "-"
    print("unpack", u / 2, tag)


def unpack_head(c: bool, pairs: list[tuple[A, int32]]) -> None:
    # an unpack head re-points the declared Optional at each element;
    # the last one is mutated through it after the loop.
    if c:
        p = None
        for p, m in pairs:  # tpyc: ok
            pass
    else:
        p: A | None = None
    if p is not None:
        p.n += 100


def scalar_head(c: bool) -> None:
    # a scalar head widens each element into the declared float, read
    # after the loop and not.
    if c:
        for h in [1, 3]:
            print("head", h / 2)
        print("head_after", h / 2)
    else:
        h: float = 0.5
    if c:
        for g in [2, 4]:
            print("head_inner", g / 4)
    else:
        g: float = 0.5
        print("head_inner", g)


def main() -> None:
    print("ctor", Meter(True).level, Meter(False).level)
    m = Meter(True)
    print("method", m.bump(True), m.bump(False))
    walrus_stmt(True)
    walrus_stmt(False)
    walrus_for_header(True)
    walrus_for_header(False)
    comprehension_walrus(True)
    comprehension_walrus(False)
    with_as(True, Ctx(1))
    with_as(False, Ctx(1))
    unpack_plain(True)
    unpack_plain(False)
    pairs = [(A(1), 1), (A(2), 2)]
    unpack_head(True, pairs)
    unpack_head(False, pairs)
    print("unpack_head", pairs[0][0].n, pairs[1][0].n)
    scalar_head(True)
    scalar_head(False)
