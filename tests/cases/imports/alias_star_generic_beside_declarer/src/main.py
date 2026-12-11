# A module importing a generic recursive alias from its declarer keeps it
# beside a star import of a relay of the same alias: the star binds the
# same declaration, so it changes nothing.
from tpy import Own, int32
from q import Tree
from relay import *
import part_reverse


def make(n: int32) -> Own[Tree[int32]]:  # tpyc: ok
    return n


def size(t: Tree[int32]) -> int32:
    match t:
        case list() as branches:
            return len(branches)
        case _:
            return 1


def main() -> None:
    print("declarer", size(make(7)))
    part_reverse.main()


main()
