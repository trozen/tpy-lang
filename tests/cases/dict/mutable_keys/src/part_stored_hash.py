# Operations between containers look a key up by the hash its own container
# stored, as CPython does: an update, a union or a difference.
from __future__ import annotations
from fixtures import K
from tpy import Own


def changed_set() -> Own[set[K]]:
    s: set[K] = set()
    for i in range(3):
        s.add(K(i, 0))
    for e in s:
        if e.n == 1:
            e.n = 1001
    return s


def changed_dict() -> Own[dict[K, int]]:
    d: dict[K, int] = {}
    for i in range(3):
        d[K(i, 0)] = i
    for k in d:
        if k.n == 1:
            k.n = 1001
    return d


def main() -> None:
    t = {K(1001, 0), K(5, 0)}
    big = {K(1001, 0), K(5, 0), K(6, 0), K(7, 0)}
    a = changed_set()
    # The algebra probes `t` and `big` by the stored hash: the changed
    # element is in neither.
    sub = a - t
    xor = a ^ t
    union = a | t
    inter = a & big
    print("stored algebra", len(sub), len(xor), len(union), len(inter),
          a <= big, a.isdisjoint(t))
    s = changed_set()
    s &= big  # tpyc: ok
    print("stored iand", len(s))
    s = changed_set()
    s -= t
    print("stored isub", len(s))
    c = set(changed_set())
    print("stored set()", len(c), K(1, 0) in c, K(1001, 0) in c)
    u: set[K] = {K(1001, 0)}
    u.update(changed_set())
    print("stored set update", len(u), K(1, 0) in u)
    e: dict[K, int] = {K(1001, 0): 9}
    e.update(changed_dict())  # tpyc: ok
    print("stored dict update", len(e), K(1, 0) in e, K(1001, 0) in e)
