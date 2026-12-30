# Same-named definitions where one module is the package or the path of the
# other: a package beside its private module, a nested class beside a
# submodule, and two public modules' protocols, one star-imported.
from left import *
from pkg import Bag, BagA, Color, ColorA, Named, NamedA
from pkg._impl import sub
from pkg.sub import X
from right import Item as ItemB


class Both:
    def own(self) -> str:
        return "own"

    def inner(self) -> str:
        return "private"


class Left:
    def left(self) -> int:
        return 5


class Right:
    def right(self) -> int:
        return 6


# Each parameter's protocol is the one its own module defines.
def call_own(x: Named) -> str:
    return x.own()


def call_private(x: NamedA) -> str:
    return x.inner()


def call_left(x: Item) -> int:
    return x.left()


def call_right(x: ItemB) -> int:
    return x.right()


# isinstance() between them, in the arm it leaves too.
def side(x: Item | ItemB) -> int:
    if isinstance(x, ItemB):
        return x.right()
    return x.left()


def also_right(x: Item) -> str:
    if isinstance(x, ItemB):
        return "both"
    return "left only"


def main() -> None:
    print("enum", Color.RED.value, ColorA.RED.value)
    print("protocol", call_own(Both()), call_private(Both()))
    own = Bag("x")
    private = BagA("y")
    own.items.append("more")
    print("generic", own.tag(), own.items, private.tag(), private.items)
    # `pkg._impl.sub.X` is a class in a class, `pkg.sub.X` one of a submodule.
    nested = sub.X()
    plain = X()
    nested.log.append("more")
    print("nested", nested.log, plain.log)
    print("public protocols", call_left(Left()), call_right(Right()))
    left = Left()
    right = Right()
    print("isinstance", side(left), side(right), also_right(left))


main()
