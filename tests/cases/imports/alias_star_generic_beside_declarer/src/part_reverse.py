# The relay's star first, then the declarer's star: the declarer's binding
# of the same declaration takes the name.
from tpy import Own, int32
from relay import *
from q import *


def make_rev(n: int32) -> Own[Tree[int32]]:  # tpyc: ok
    return n


def size_rev(t: Tree[int32]) -> int32:
    match t:
        case list() as branches:
            return len(branches)
        case _:
            return 1


def main() -> None:
    print("declarer_after", size_rev(make_rev(7)))
