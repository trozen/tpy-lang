# A @nomove value moves into a union's inline storage, the first declaration
# included: refused (LANGUAGE_FEATURES "Movability").
from __future__ import annotations
from tpy import int32, Own, nomove


@nomove
class P1:
    def __init__(self, v: int32) -> None:
        self.v = v


@nomove
class P2:
    def __init__(self, v: int32) -> None:
        self.v = v


def val(u: P1 | P2) -> int32:
    if isinstance(u, P1):
        return u.v
    return u.v


def mk(k: int32) -> int32:
    u: P1 | P2 = P1(k)  # tpyc: error(/cannot move a P1 into 'u' here: P1 is not movable .marked @nomove./)
    if k > 100:
        u = P2(k)
    return val(u)


def main() -> None:
    print(mk(3))


main()
