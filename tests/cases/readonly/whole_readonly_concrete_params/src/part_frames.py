# Frame positions: a @readonly generator, async def, closures and a
# comprehension in a @readonly body pass a parameter on, and a generator
# callee takes a readonly `P | None`.
import asyncio
from typing import Callable, Iterator
from tpy import readonly, int32, Own
from fixtures import P, area


# generator
@readonly
def gen(p: P) -> Iterator[int32]:
    yield area(p)  # tpyc: ok
    yield area(p) + 1


# generator callee with a `P | None` parameter
@readonly
def opt_gen(p: P | None) -> Iterator[int32]:
    if p is not None:
        yield area(p)


@readonly
def sum_opt_gen(p: P | None) -> int32:
    s = 0
    for v in opt_gen(p):  # tpyc: ok
        s += v
    return s


# async def
@readonly
async def area_later(p: P) -> int32:
    return area(p)  # tpyc: ok


# lambda and nested def inside a @readonly body; the lambda's copy warning
# is the lambda-capture rule, which the explicit `p: readonly[P]` twin
# warns the same
@readonly
def via_closures(p: P) -> int32:
    f: Callable[[], int32] = lambda: area(p)  # tpyc: warning(/lambda at line \d+ copies the object 'p' refers to/)
    def g() -> int32:
        return area(p) * 2  # tpyc: ok
    return f() + g()


# comprehension
@readonly
def scaled(p: P) -> Own[list[int32]]:
    return [area(p) * k for k in range(1, 3)]  # tpyc: ok


def main() -> None:
    p = P(2, 3)
    for v in gen(p):
        print("generator:", v)
    print("generator: optional", sum_opt_gen(p), sum_opt_gen(None))
    print("async:", asyncio.run(area_later(p)))
    print("closure:", via_closures(p))
    print("comprehension:", scaled(p))
    p.w = 1
    print("comprehension:", scaled(p))
    print("generator: optional", sum_opt_gen(p))
