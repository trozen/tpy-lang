# A readonly dict / set lends its keys readonly through every way of
# iterating it: a method declared @readonly reads them.
from __future__ import annotations
from tpy import readonly


class R:
    def __init__(self, n: int) -> None:
        self.n = n

    @readonly
    def val(self) -> int:
        return self.n

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, o: R) -> bool:
        return self.n == o.n


def read_all(d: readonly[dict[R, str]], s: readonly[set[R]]) -> None:
    for k in d:
        print("ro iter", k.val())  # tpyc: ok
    for k in d.keys():
        print("ro keys", k.val())  # tpyc: ok
    for k, v in d.items():
        print("ro items", k.val(), v)  # tpyc: ok
    it = d.__iter__()
    for k in it:
        print("ro dict __iter__", k.val())  # tpyc: ok
    si = s.__iter__()
    for e in si:
        print("ro set __iter__", e.val())  # tpyc: ok


def main() -> None:
    d = {R(1): "a"}
    s = {R(2)}
    read_all(d, s)
