# A value read passes over a variable of the module that is never bound and
# finds the star's function or the import's module, not the builtin; a loop at
# module level takes the name of a module a star brings; a star keeps an import
# above it of another name of its module; and a local or parameter named like a
# generic type is read by subscript as any other.
import kept as shelf
from math import sin as abs
from math import *
from typing import Callable
from tpy import Own as items, int32
from fixtures import *

if False:
    len = 17
    shelf = 3


def refill(b: shelf.Box) -> None:
    b.n += 1


def measured() -> None:
    box = shelf.Box(6)
    refill(box)
    print("never bound, in a body:", len("ab"), box.n)


class Reader:
    def second(self, items: list[int32]) -> int32:
        items[0] += 1
        return items[1]


def shadowed(items: list[int32]) -> None:
    items[1] = 20

    def nested(items: list[int32]) -> int32:
        return items[0]

    print("parameter, nested, method:", items[1], nested(items), Reader().second(items))


def pick(f: Callable[[list[int32]], int32], xs: list[int32]) -> int32:
    return f(xs)


def shadowed_locals() -> None:
    dict = [4, 5]
    dict[0] += 1
    print("local, comprehension:", dict[0], [tuple[1] for tuple in [[1, 2], [3, 4]]])
    for list in [[7, 8]]:
        list[0] = 9
        print("loop target:", list[0])
    print("lambda parameter:", pick(lambda set: set[1], dict))


def main() -> None:
    measured()
    print("import kept by the star of its module:", abs(-1.0) < 0.0, cos(0.0))
    held = [1, 2]
    shadowed(held)
    print("written through:", held)
    shadowed_locals()


print("never bound, at module level:", len("abc"))
for tray in [1, 2]:
    pass
print("loop over a star's module:", tray)
