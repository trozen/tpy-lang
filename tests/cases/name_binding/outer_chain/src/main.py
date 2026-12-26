# A module-level name means the module's own definition or explicit import, then
# the star import that brings it, then the builtin, in every type position.
from tpy import int32
from fixtures import *
import part_declared
import part_list
import part_markers
import part_markers_back
import part_modules
import part_positions
import part_vars


# Hides the enum the star brings.
class Shade:
    def __init__(self, v: int32) -> None:
        self.v = v


# As a base class, in a field, and in a `type` body with a default.
class Dusk(Shade):
    pass


class Pair:
    left: Shade

    def __init__(self) -> None:
        self.left = Shade(3)


type MaybeShade = Shade | None


def lighten(s: MaybeShade = None) -> int32:
    if s is None:
        return 0
    s.v -= 1
    return s.v


# Raised and caught, over the star's enum.
class Alarm(Exception):
    pass


# Hides the `@dynamic` protocol the star brings, whose C++ class it is not.
class Walker:
    def __init__(self, steps: int32) -> None:
        self.steps = steps


def walk(ws: list[Walker]) -> Walker:
    ws[0].steps += 1
    return ws[0]


# Its name is also one of `tpy`, which this module does not import.
class Span:
    def __init__(self, width: int32) -> None:
        self.width = width


# Names itself, over the star's class and the builtin.
class slice:
    def __init__(self, start: int32) -> None:
        self.start = start

    def moved(self, other: slice) -> "slice":
        other.start += self.start
        return other


def darken(s: Shade) -> None:
    s.v += 1


def widen(s: Span) -> None:
    s.width *= 2


# The star's class, not the builtin exception.
def expire(t: TimeoutError) -> None:
    t.v += 9


# `Later` is bound by nothing above: a forward reference.
def reach(x: "Later") -> None:
    x.n += 1


class Later:
    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    shade = Shade(1)
    darken(shade)
    print("own class over star enum:", shade.v)
    dusk = Dusk(5)
    darken(dusk)
    pair = Pair()
    darken(pair.left)
    print("base, field, type body:", dusk.v, pair.left.v, lighten(), lighten(dusk), dusk.v)
    try:
        raise Alarm()
    except Alarm:
        print("raised and caught")
    walkers = [Walker(6)]
    walk(walkers).steps += 10
    print("own class over star protocol:", walkers[0].steps)
    span = Span(4)
    widen(span)
    print("own Span:", span.width)
    first = slice(1)
    moved = slice(2).moved(first)
    moved.start += 10
    print("class naming itself:", first.start)
    t = TimeoutError(1)
    expire(t)
    print("star class over builtin:", t.v)
    print("star function over builtin:", len("abc"))
    later = Later(0)
    reach(later)
    print("forward reference:", later.n)
    part_declared.main()
    part_list.main()
    part_markers.main()
    part_markers_back.main()
    part_modules.main()
    part_positions.main()
    part_vars.main()


main()
