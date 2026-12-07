# The lifetime analysis reads an unpack as its scalar twin `p = t[i]`: the
# same warning at a block's end, the same verdict in a generator.
from typing import Iterator
from tpy import int32, readonly
from fixtures import P


# block end: `t` dies with the `if` while the target still refers to its
# element. Run with c=False only: with c=True the read after the block uses
# freed storage (CPython prints 1), so the section pins the warning and runs
# the path both agree on.
def unpack_scope(c: bool) -> None:
    q = P(0)
    a = q
    if c:
        t = (P(1), 1)
        a, k = t  # tpyc: warning(/'t' is freed at the end of this block/)
    print("mir_scope", a.x)


def twin_scope(c: bool) -> None:
    q = P(0)
    a = q
    if c:
        t = (P(1), 1)
        a = t[0]
        k = t[1]  # tpyc: warning(/'t' is freed at the end of this block/)
    print("mir_scope_twin", a.x)


class Pair:
    pair: tuple[int32, int32]

    def __init__(self) -> None:
        self.pair = (1, 2)

    # a generator method: unpack a field of self, as its twin below
    def gen_unpack(self) -> Iterator[int32]:  # tpyc: mir(covered)
        a, b = self.pair
        yield a
        yield b

    def gen_twin(self) -> Iterator[int32]:  # tpyc: mir(covered)
        a = self.pair[0]
        b = self.pair[1]
        yield a
        yield b


class RefPair:
    pair: tuple[P, int32]

    def __init__(self) -> None:
        self.pair = (P(1), 2)

    # a reference target written after a yield: the frame's hoisted target
    # is not analyzed yet, for the unpack and its twin alike. The pair pins a
    # frame refusal the twin shares, not the unpack's own lowering.
    def gen_unpack(self) -> Iterator[int]:  # tpyc: mir(uncovered /unsupported hoisted value/)
        p, n = self.pair
        yield n
        p.x += 10  # writes self.pair[0]
        yield p.x

    def gen_twin(self) -> Iterator[int]:  # tpyc: mir(uncovered /unsupported hoisted value/)
        p = self.pair[0]
        n = self.pair[1]
        yield n
        p.x += 10  # writes self.pair[0]
        yield p.x


class Wide:
    pair: tuple[int32, int32]

    def __init__(self) -> None:
        self.pair = (2, 3)


# element read: the warning quotes the line that reads the target after the
# block, as the twin's does. Run with c=False only, as the block-end section:
# with c=True `h` refers to freed storage, where CPython returns 5.
def read_after_unpack(c: bool) -> int32:
    outer = Wide()
    h = outer
    if c:
        short = Wide()
        h = short  # tpyc: warning(/used on line 89/)
    a, b = h.pair  # the read the warning quotes
    return a + b


def read_after_twin(c: bool) -> int32:
    outer = Wide()
    h = outer
    if c:
        short = Wide()
        h = short  # tpyc: warning(/used on line 99/)
    a = h.pair[0]  # the read the warning quotes
    b = h.pair[1]
    return a + b


# a multi-line unpack: the quoted line is the source's, not the statement's
# first line
def read_after_multiline(c: bool) -> int32:
    outer = Wide()
    h = outer
    if c:
        short = Wide()
        h = short  # tpyc: warning(/used on line 114/)
    (a,
     b) = (
        h.pair)  # the read the warning quotes
    return a + b


def read_after_multiline_twin(c: bool) -> int32:
    outer = Wide()
    h = outer
    if c:
        short = Wide()
        h = short  # tpyc: warning(/used on line 125/)
    a = (
        h.pair[0])  # the read the warning quotes
    b = h.pair[1]
    return a + b


# a planned temporary beside the unpack: the loop keeps the `Bag(v)` it
# iterates, so the body needs a temporary plan, which the unpack must not
# prevent -- the unpack and its twin get the same verdict
class Bag:
    xs: list[int32]

    def __init__(self, v: int32) -> None:
        self.xs = [v, v + 1]


def bag_items(b: readonly[Bag]) -> readonly[list[int32]]:
    return b.xs


def planned_unpack(t: tuple[P, int32], v: int32) -> int:  # tpyc: mir(certified)
    p, n = t
    total = n
    for c in bag_items(Bag(v)):
        total += c
    p.x += total  # writes t[0]
    return p.x


def planned_twin(t: tuple[P, int32], v: int32) -> int:  # tpyc: mir(certified)
    p = t[0]
    n = t[1]
    total = n
    for c in bag_items(Bag(v)):
        total += c
    p.x += total  # writes t[0]
    return p.x


# bounds-safe index: the guarded `xs[i]` is read in place; a write through
# the reference target reaches the list's record. The twin `p = xs[i][0]`
# in the guarded block is refused by THIR
# (BUGS.md#branch-list-tuple-elem-bind-rejects), so the unpack stands alone.
def bounds_unpack(xs: list[tuple[P, int]], i: int32) -> int:  # tpyc: mir(certified)
    if 0 <= i < len(xs):
        p, n = xs[i]  # tpyc: bounds_safe(xs)
        p.x += n
        return xs[i][0].x
    return -1


def main() -> None:
    unpack_scope(False)
    twin_scope(False)
    s = Pair()
    print("mir_gen", [v for v in s.gen_unpack()], [v for v in s.gen_twin()])
    r = RefPair()
    print("mir_gen_ref", [v for v in r.gen_unpack()], r.pair[0].x)
    print("mir_gen_ref_twin", [v for v in r.gen_twin()], r.pair[0].x)
    print("mir_read_after", read_after_unpack(False), read_after_twin(False),
          read_after_multiline(False), read_after_multiline_twin(False))
    tp = (P(1), 2)
    print("mir_planned", planned_unpack(tp, 3), planned_twin(tp, 3), tp[0].x)
    xs = [(P(1), 2), (P(3), 4)]
    print("mir_bounds", bounds_unpack(xs, 1), xs[1][0].x, bounds_unpack(xs, 5))
