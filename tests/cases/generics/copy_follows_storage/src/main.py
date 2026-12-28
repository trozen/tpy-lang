# A generic class is copied exactly when the class written out by hand is: a
# type argument counts only through what is stored. Each section runs the
# generic at a `@nocopy` argument beside the written-out class.
from __future__ import annotations
from typing import Any, Callable
from tpy import copy, int32, take_ptr
import part_captures
import part_nested_defs
import part_shapes
import part_tuple_positions
import part_tuples
import part_yields
from fixtures import N, Points, PointsN


def copy_call() -> None:
    n = N(1)
    g = Points[N](take_ptr(n), 2)
    w = PointsN(take_ptr(n), 2)
    g2 = copy(g)  # tpyc: ok
    w2 = copy(w)
    g2.k = 3
    w2.k = 3
    # The copy shares what it points at.
    g2.p.k += 10
    w2.p.k += 10
    print("copy", g.k, g2.k, w.k, w2.k, n.k)


def held_by_callable() -> None:
    n = N(1)
    f: Callable[[], int32] = Points[N](take_ptr(n), 5)  # tpyc: ok
    h: Callable[[], int32] = PointsN(take_ptr(n), 5)
    print("callable", f(), h())


def boxed() -> None:
    n = N(1)
    a: Any = Points[N](take_ptr(n), 6)  # tpyc: ok
    b: Any = PointsN(take_ptr(n), 6)
    print("any", a is not None, b is not None)


def main() -> None:
    copy_call()
    held_by_callable()
    boxed()
    part_captures.main()
    part_nested_defs.main()
    part_shapes.main()
    part_tuple_positions.main()
    part_tuples.main()
    part_yields.main()


main()
# A module-level statement, over a module-level object.
held = N(1)
pair = (held, 1)  # tpyc: ok
pair[0].k += 10
print("module", held.k, pair[0].k)
