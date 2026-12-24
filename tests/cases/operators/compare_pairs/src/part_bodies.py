# Comparisons whose methods the classes write, in the bodies the core file
# does not cover: async, a generator expression, a match guard, a generic class,
# a class constant.
import asyncio
from typing import Final
from tpy import int32


class Mark:
    v: int32

    def __init__(self, v: int32):
        self.v = v

    def __eq__(self, o: "Mark") -> bool:
        return self.v == o.v

    def __lt__(self, o: "Mark") -> bool:
        return self.v < o.v

    # Asked for `>=`, never the opposite of `<`.
    def __ge__(self, o: "Mark") -> bool:
        print("ge")
        return self.v >= o.v


async def awaited(a: Mark, b: Mark) -> str:
    before = a < b
    await asyncio.sleep(0)
    after = a >= b  # after a suspension: the operands live in the frame
    return str(before) + " " + str(after)


def guarded(n: int32, a: Mark, b: Mark) -> str:
    match n:
        case 1 if a != b:
            return "one, unequal"
        case 1 if b >= a:
            return "one, equal"
        case _:
            return "other"


class Bounds[T]:
    lo: T
    hi: T

    def __init__(self, lo: T, hi: T):
        self.lo = lo  # tpyc: warning(/may copy T into field/)
        self.hi = hi  # tpyc: warning(/may copy T into field/)

    def same(self, o: "Bounds[T]") -> bool:
        return self.lo == o.lo and not (self.hi != o.hi)


class Limits:
    ABOVE: Final[bool] = 3 > 2


def main() -> None:
    print("class constant", Limits.ABOVE)
    a = Mark(1)
    b = Mark(2)
    waited = asyncio.run(awaited(a, b))
    print("async", waited)
    ms = [Mark(3), Mark(1), Mark(2)]
    print("genexpr", sum(m.v for m in ms if m < b or m == Mark(3)))
    guards = [guarded(1, a, b), guarded(1, a, Mark(1)), guarded(2, a, b)]
    print("guard", guards)
    r = Bounds(1, 5)
    print("generic class", r.same(Bounds(1, 5)), r.same(Bounds(1, 6)))
    t = Bounds("a", "b")
    print("generic class", t.same(Bounds("a", "c")))
