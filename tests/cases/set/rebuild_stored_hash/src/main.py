# Rebuilding a set or dict from another hashes and compares as CPython 3.12
# does, per operation, over two equal keys stored under one hash.
from __future__ import annotations
from typing import Iterator
from tpy import int32, own_iter

CALLS = [0, 0]


class K:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def __hash__(self) -> int:
        CALLS[0] += 1
        return 0

    def __eq__(self, other: K) -> bool:
        CALLS[1] += 1
        return self.x == other.x


class KSet(set[K]):
    pass


class Sevens(set[int32]):
    def __iter__(self) -> Iterator[int32]:
        yield 7


def reset() -> None:
    CALLS[0] = 0
    CALLS[1] = 0


def show(op: str, n: int32) -> None:
    print(op, n, "hash", CALLS[0], "eq", CALLS[1])


def sets() -> None:
    s = {K(1), K(2)}
    for k in s:
        k.x = 1  # both elements now equal, under one stored hash
    reset()
    # The subject: entries transfer uncompared.
    t1 = set(s)  # tpyc: warning(/copies K elements/)
    show("set(s)", len(t1))
    reset()
    t2 = s.copy()
    show("s.copy()", len(t2))
    reset()
    t3: set[K] = set()
    t3.update(s)  # the subject: an empty target takes the entries uncompared
    show("set().update(s)", len(t3))
    reset()
    s.update(s)  # the subject: a self-update compares nothing
    show("s.update(s)", len(s))
    one = {K(1)}
    reset()
    one.update(s)  # a non-empty target still compares
    show("{k}.update(s)", len(one))


def dicts() -> None:
    d = {K(1): 1, K(2): 2}
    for k in d:
        k.x = 1
    reset()
    # The subject: the dict's stored hashes, compared.
    e1 = set(d)  # tpyc: warning(/copies K elements/)
    show("set(d)", len(e1))
    reset()
    # A view rehashes each key.
    e2 = set(d.keys())  # tpyc: warning(/copies K elements/)
    show("set(d.keys())", len(e2))
    reset()
    e3: dict[K, int32] = {}
    e3.update(d)  # the subject: an empty target takes the entries uncompared
    show("{}.update(d)", len(e3))
    reset()
    d.update(d)  # the subject: a self-update compares nothing
    show("d.update(d)", len(d))
    one = {K(1): 0}
    reset()
    one.update(d)  # a non-empty target still compares
    show("{k: v}.update(d)", len(one))


def moves() -> None:
    s = {K(1), K(2)}
    for k in s:
        k.x = 1
    reset()
    t = set(s)  # the subject: at s's last use the set itself moves, unhashed
    show("set(s) last use", len(t))
    sub = KSet()
    sub.add(K(1))
    sub.add(K(2))
    for k in sub:
        k.x = 1
    reset()
    # The subject: a set subclass's table is copied, as any set's is.
    u = set(sub)  # tpyc: warning(/copies K elements/)
    show("set(sub)", len(u))
    sev = Sevens()
    sev.add(42)
    # The subject: set() copies the stored elements, never calling the
    # subclass's own __iter__ (list() does call it).
    print("set(sub) skips __iter__", list(set(sev)), list(sev))


def drains() -> None:
    # An explicit drain rehashes each key, where CPython's own_iter hands the
    # container itself to set() (BUGS.md#own-iter-set-drain-rehashes): this
    # section prints no call counts.
    d = {K(1): 1, K(2): 2}
    e = set(own_iter(d))  # tpyc: ok
    print("drain set(own_iter(d))", len(e), K(1) in e, K(2) in e)
    s = {K(1), K(2)}
    t = set(own_iter(s))  # tpyc: ok
    print("drain set(own_iter(s))", len(t), K(1) in t, K(2) in t)
    it = own_iter({"alpha": 1, "beta": 2})
    first = set(it)
    # A drain used again reads the keys it already moved out
    # (BUGS.md#own-iter-drain-reuse-moved-from); the set it builds still
    # finds every key it holds, so this output cannot show the divergence.
    again = set(it)  # tpyc: ok
    print("drain reused", "alpha" in first, all(w in again for w in again))


def main() -> None:
    sets()
    dicts()
    moves()
    drains()


main()
