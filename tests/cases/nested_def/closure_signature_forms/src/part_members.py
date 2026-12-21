# A nested def in a generator or an async body is a member of its frame:
# the parameter forms the plain function spells, an `Fn` as a
# `std::function`.
import asyncio
from typing import Iterator
from tpy import int32, int64, Fn, Own, SpanIter, StrView, nocopy, nomove, readonly
from fixtures import P
from part_errors import Bad, inner


def forms(xs: list[int32], p: P) -> Iterator[int32]:
    def total(v: list[int32], r: readonly[list[int32]], s: str) -> int32:
        v.append(1)
        return len(v) + len(r) + len(s)

    def bump(q: P) -> None:
        q.n += 10

    def same(q: P) -> P:
        return q

    yield total(xs, xs, "ab")
    bump(p)
    yield p.n
    same(p).n += 100
    yield p.n


def callback(k: int32) -> Iterator[int32]:
    # A member declares no template for its `Fn` parameter.
    def ap(f: Fn[[int32], int32]) -> int32:
        return f(k)

    yield ap(lambda x: x + 1)


def owned(k: int32) -> Iterator[int32]:
    def eat(q: Own[P], t: tuple[int32, str], b: bytearray, r: readonly[bytearray]) -> int32:
        b.append(1)
        return q.n + t[0] + len(b) + len(r)

    data = bytearray(b"xy")
    yield eat(P(k), (1, "a"), data, bytearray(b"z"))
    yield len(data)


def optional(p: P) -> Iterator[int32]:
    # Value Optional parameters, by view and by value.
    def poke(r: str | None, n: int32 | None) -> int32:
        return (0 if r is None else 3) + (0 if n is None else 1)

    yield poke("abc", 4)
    yield poke(None, None)


def staged(log: list[int32]) -> Iterator[int32]:
    # With no result the member's `return` through a `finally` holds nothing.
    def note(n: int32) -> None:
        try:
            if n < 0:
                return
            log.append(n)
        finally:
            log.append(0)

    note(4)
    note(-1)
    yield len(log)


class Rows:
    cursors: list[SpanIter[int32]]

    def __init__(self) -> None:
        self.cursors = []


def lent(rows: Rows) -> Iterator[int32]:
    # The pointer form of a container of a runtime type is held as it is.
    def keep(xs: list[SpanIter[int32]]) -> list[SpanIter[int32]] | None:
        try:
            return xs
        finally:
            print("member kept")

    yield 0 if keep(rows.cursors) is None else 7


def count(x: P | int32) -> int32:
    if isinstance(x, P):
        return x.n
    return x


def overridden(x: P) -> Iterator[int32]:
    # A value the `finally` discards is not converted to the union result.
    def choose(y: P, t: tuple[int32, int32]) -> P | int32:
        try:
            return t[0]
        finally:
            return y

    yield count(choose(x, (8, 9)))


@nocopy
@nomove
class Pinned:
    def __init__(self, n: int32) -> None:
        self.n = n


def unmoved(n: int32) -> Iterator[int32]:
    # An immovable value the `finally` discards is not moved into the union
    # result.
    def pick(x: int32) -> Own[Pinned | StrView | int32]:
        try:
            return Pinned(x)
        finally:
            return x

    yield n


def handled(x: int32) -> Iterator[int32]:
    # The member handles the error of a call itself.
    def call(y: int32) -> int32:
        try:
            return inner(y)
        except Bad:
            return 7

    yield call(x)
    yield call(-1)


def unpacked(ps: list[P], ts: list[tuple[P, int32]],
             us: list[tuple[int32 | int64, int32]]) -> Iterator[int32]:
    # `del` of a borrowed loop variable and unpacked name, and an unpacked
    # value union.
    def each(qs: list[P], vs: list[tuple[P, int32]],
             ws: list[tuple[int32 | int64, int32]]) -> int32:
        for q in qs:
            q.n += 1
            del q
        a, n = vs[0]
        a.n += 1
        del a
        x, k = ws[1]
        return k + n + (1 if isinstance(x, int64) else 0)

    yield each(ps, ts, us)


async def coroutine(xs: list[int32]) -> int32:
    def push(v: list[int32], n: int32) -> int32:
        v.append(n)
        return len(v)

    first = push(xs, 8)
    await asyncio.sleep(0)
    return first + push(xs, 9)


def main() -> None:
    xs: list[int32] = [1, 2]
    p = P(3)
    print("member", list(forms(xs, p)), xs, p.n)
    print("member fn", list(callback(3)))
    print("member owned", list(owned(5)))
    print("member optional", list(optional(p)))
    log: list[int32] = []
    print("member finally", list(staged(log)), log)
    kept = list(lent(Rows()))
    print("member lent", kept)
    print("member overridden", list(overridden(p)), list(unmoved(2)))
    print("member handled", list(handled(1)))
    ps = [P(1)]
    ts = [(P(4), 7)]
    us: list[tuple[int32 | int64, int32]] = [(int64(5), 1), (int32(2), 2)]
    print("member unpacked", list(unpacked(ps, ts, us)), ps[0].n, ts[0][0].n, len(us))
    print("member async", asyncio.run(coroutine(xs)), xs)
