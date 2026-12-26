# Two import statements naming one module each keep the names they bind: two
# aliases, a star after a from-list, relative and absolute forms, the package's
# own star, a submodule its package's star brings, and a module another module
# imports.
import store
import store as alias
import pkg.leaf as early
import pkg.leaf
from store import V
from store import *
from pkg import *
from pkg import leaf as once, leaf as again
from relay import *
from relay import store as through
import pkg.user
import part_listed


def bump(a: store.Box, b: alias.Box) -> None:
    a.n += 1
    b.n += 10


def grow(t: pkg.leaf.Thing) -> None:
    t.v += 1


def main() -> None:
    box = alias.Box(1)
    bump(box, box)
    print("two names of one module:", box.n, store.count, alias.count)
    print("star after a from-list:", V, N)
    # `leaf` is a submodule `pkg` imports and lists in `__all__`.
    print("submodule through a star:", leaf.twice(4))
    print("alias above the plain import:", early.first, pkg.leaf.first)
    thing = once.Thing(1)
    grow(thing)
    print("type through a package:", thing.v)
    print("one submodule under two names:", once.first, again.twice(5))
    held = through.Box(3)
    bump(held, held)
    print("a relayed module:", held.n, through.count, other.count)
    pkg.user.main()
    part_listed.main()


main()
