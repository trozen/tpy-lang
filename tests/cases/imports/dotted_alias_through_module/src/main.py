# Dotted and renamed annotations resolve through the module that binds the
# name -- a `type` alias of a class, a re-exported class or enum, a protocol
# bound -- never to a local class of the same short name.
from tpy import int32
from leaf import Alias as W
import bridge
import leaf


class Item:  # same short name as leaf.Item, which leaf.Alias names
    # Annotated: without it the field is lost
    # (BUGS.md#local-class-imported-module-record-name-field).
    v: int32

    def __init__(self) -> None:
        self.v = 42

    def val(self) -> int32:
        return self.v


def bump_dotted(x: leaf.Alias) -> None:  # tpyc: ok
    x.v += 1


def bump_renamed(x: W) -> None:  # tpyc: ok
    x.v += 1


def through_bridge(a: bridge.Item, c: bridge.Color, n: leaf.Num) -> int32:  # tpyc: ok
    return a.val() + c.value + n


def bound[T: leaf.HasV](h: T) -> int32:
    return h.v


def main() -> None:
    it = leaf.Item(2)
    # Each write is seen through `it`: the parameter aliases it.
    bump_dotted(it)
    print("dotted alias:", it.val())
    bump_renamed(it)
    print("renamed alias:", it.val())
    print("re-exported:", through_bridge(it, leaf.Color.RED, 4))
    print("protocol bound:", bound(it))
    print("local:", Item().val())


main()
