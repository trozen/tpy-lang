# Uses an alias bound through two star hops.
from hop import *


def hop_add(t: Tree) -> None:
    if isinstance(t, list):
        t.append(6)


def size(t: Tree) -> int:
    if isinstance(t, list):
        return len(t)
    return 1


def main() -> None:
    t: Tree = [1]
    hop_add(t)  # tpyc: ok
    print("star_two_hop", size(t))
