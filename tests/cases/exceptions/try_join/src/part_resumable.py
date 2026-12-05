# The try join in a generator and an async function: the joined name is one
# frame slot whatever arm bound it.
import asyncio
from typing import Iterator


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def gen(c: bool) -> Iterator[int]:
    # generator: every arm yields, the joined name is read after the try.
    try:
        risky(c)
        yield 1
    except ValueError:
        yield -1
        v = 10
    else:
        yield 2
        v = 20
    finally:
        print("gen fin", c)
    yield v  # tpyc: ok


def gen_def_in_finally(c: bool) -> Iterator[int]:
    # generator: a nested def in the finally, then a yield after the try,
    # which is not inside the finally.
    try:
        risky(c)
        v = 1
    except ValueError:
        v = 2
    finally:
        def note() -> str:
            return "fin"
        print("gen_def_in_finally", note())
    yield v  # tpyc: ok


def gen_handler_return(c: bool) -> Iterator[int]:
    # generator: the handler's return runs the finally, which writes the
    # function's `x`, not the caught exception.
    yield 0
    try:
        risky(c)
    except ValueError as x:
        print("gen_handler_return handler", x)
        return
    finally:
        x = 33  # tpyc: ok
        print("gen_handler_return finally", x)
    print("gen_handler_return after", x)
    yield 1


class Two:
    def __enter__(self) -> int:
        return 2

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


def gen_keyword_target() -> Iterator[int]:
    # generator: a `with` target named like a C++ keyword is the frame's
    # escaped field at its `__enter__` assignment too.
    with Two() as switch:
        pass
    yield switch  # tpyc: ok


async def tick() -> int:
    await asyncio.sleep(0)
    return 5


async def coro(c: bool) -> int:
    # async: the arms await, the joined name is read after the try.
    try:
        risky(c)
        w = await tick()
    except ValueError:
        w = 100 + await tick()
    return w  # tpyc: ok


async def coro_handler_return(c: bool) -> int:
    # async: the same, after a suspension.
    await tick()
    try:
        risky(c)
    except ValueError as x:
        print("coro_handler_return handler", x)
        return 1
    finally:
        x = 33  # tpyc: ok
        print("coro_handler_return finally", x)
    return x


async def run_all() -> None:
    w1 = await coro(True)
    w2 = await coro(False)
    print("async", w1, w2)
    h1 = await coro_handler_return(True)
    h2 = await coro_handler_return(False)
    print("coro_handler_return", h1, h2)


def main() -> None:
    g1 = list(gen(True))
    g2 = list(gen(False))
    print("gen", g1, g2)
    d1 = list(gen_def_in_finally(True))
    d2 = list(gen_def_in_finally(False))
    print("gen_def_in_finally", d1, d2)
    r1 = list(gen_handler_return(True))
    r2 = list(gen_handler_return(False))
    print("gen_handler_return", r1, r2)
    print("gen_keyword_target", list(gen_keyword_target()))
    asyncio.run(run_all())
