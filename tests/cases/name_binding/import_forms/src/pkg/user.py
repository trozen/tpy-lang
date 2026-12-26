from . import *
from . import leaf as named
from .leaf import first
from .leaf import third
from pkg.leaf import second


# A submodule a relative import binds qualifies a type.
def grow(t: named.Thing) -> None:
    t.v += 1


def main() -> None:
    t = named.Thing(1)
    grow(t)
    print("relative submodule in a type:", t.v)
    print("relative and absolute:", first, second)
    print("two relative imports of one module:", first + third)
    print("the package's own star:", base, leaf.twice(1))
