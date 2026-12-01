# The record shapes known before the record traits are solved: a return
# exception keeps `message` as its own field (its thrown bases are not part
# of its struct); a generic recursive alias as a base's type argument is
# finalized before the inherited constructor is built. Also the plain aliases
# part_marker_rebuilds imports, expanded under a marker there.
from tpy import ReturnException, error_return, int32


class Item:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


type ImpInt = int32
type ImpPair = tuple[Item, int32]
type Tree[T] = T | list[Tree[T]]


class Holder[T]:
    x: T

    def __init__(self, x: T) -> None:
        # The field stores its own copy of a reference-type T (CPython
        # would share it): the warning names that copy.
        self.x = x  # tpyc: warning(/may copy T into field/)


# The inherited constructor takes `Tree[int32]` whichever alternative it holds.
class TreeHolder(Holder[Tree[int32]]):  # tpyc: ok
    pass


class Refused(ReturnException, Exception):
    def __init__(self, message: str) -> None:  # tpyc: warning(/default-constructs the .Exception. part/)
        self.message = message  # tpyc: ok -- a field of Refused itself


@error_return(Refused)
def check(x: int32) -> int32:
    if x < 0:
        raise Refused("negative")
    return x


def main() -> None:
    leaf: Tree[int32] = 3
    branch: Tree[int32] = [1, 2]
    TreeHolder(leaf)
    TreeHolder(branch)
    print("shape alias base: ok")
    try:
        v = check(-1)
        print("shape return exception:", v)
    except Refused as e:
        print("shape return exception:", e.message)
