# A generic `V | None` result of `get(k, default)` bound for the FIRST time in
# both arms of an if / else: each arm takes the hedged copy its straight-line
# twin takes.
from typing import Callable
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def generic_both[V](d: dict[str, V | None], k: str, fk: str,
                    read: Callable[[V], int32]) -> int32:
    dflt = d[fk]
    if k == "a":
        # if arm: the name's first binding
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    else:
        m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    if m is None:
        return -1
    return read(m)


def read_int(v: int32) -> int32:
    return v


def read_p(p: P) -> int32:
    return p.n


def main() -> None:
    c: dict[str, int32 | None] = {"a": 1, "n": None, "s": 7}
    print("generic_both int", generic_both(c, "a", "n", read_int),
          generic_both(c, "z", "s", read_int), generic_both(c, "z", "n", read_int))
    po: dict[str, P | None] = {"a": P(4), "n": None, "s": P(6)}
    print("generic_both P", generic_both(po, "a", "n", read_p),
          generic_both(po, "z", "s", read_p), generic_both(po, "z", "n", read_p))
