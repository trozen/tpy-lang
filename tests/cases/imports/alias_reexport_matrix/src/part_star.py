# Uses the shapes and tpy aliases star_relay's star imports re-export.
from star_relay import *


def widen(s: Shape) -> None:
    if isinstance(s, Rect):
        s.w *= 2


def add_leaf(t: Tree) -> None:
    if isinstance(t, list):
        t.append(5)


def half(x: float64) -> float64:
    return x / 2


def size(t: Tree) -> int:
    if isinstance(t, list):
        return len(t)
    return 1


def main() -> None:
    r = Rect(3)
    widen(r)  # tpyc: ok
    print("star", r.w)
    t: Tree = [7]
    add_leaf(t)  # tpyc: ok
    print("star_recursive", size(t))
    w: float32 = 2.5
    print("star_tpy", half(3.0), w)
