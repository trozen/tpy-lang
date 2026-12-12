# Resolver sites in a generator, an async def, comprehensions, a generator
# expression, and a lambda analyzed once per overload candidate (which
# selects per candidate).
import asyncio
from typing import Callable, Iterator

from tpy import dispatch
from rq import q_inc, q_name


class Counter:
    def __init__(self, n: int) -> None:
        self.n = n

    def inc(self) -> "Counter":
        self.n += 1
        return self


def inc_int(x: int) -> int:
    return x + 1


def gen(c: Counter, k: int) -> Iterator[int]:
    for i in range(k):
        q_inc(c)  # tpyc: ok
        yield q_inc(i)  # tpyc: ok


async def coro(c: Counter) -> int:
    q_inc(c)  # tpyc: ok
    await asyncio.sleep(0)
    return q_inc(q_inc(c.n))  # tpyc: ok


def name_counter(c: Counter) -> int:
    return c.n * 10


@dispatch
def run[R](f: Callable[[Counter], R]) -> R:
    return f(Counter(4))


@dispatch
def run[R](f: Callable[[str], R]) -> R:
    return f("abc")


def main() -> None:
    c = Counter(0)
    print("generator", list(gen(c, 3)), c.n)
    print("async", asyncio.run(coro(c)), c.n)
    print("comprehension", [q_inc(i) for i in range(3)])  # tpyc: ok
    print("comprehension method", [q_inc(c).n for _ in range(2)], c.n)  # tpyc: ok
    print("genexpr", sum(q_inc(i) for i in range(4)))  # tpyc: ok
    # the str candidate's selection (`name_str`, undefined) fails, the
    # Counter candidate's wins
    print("overload lambda", run(lambda x: q_name(x)))  # tpyc: ok
