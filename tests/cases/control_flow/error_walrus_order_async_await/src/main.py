# A walrus target read under a conditional `await` in a sibling argument is refused,
# though the `await` is lifted later (docs/LANGUAGE_FEATURES.md "Walrus order").
import asyncio

from tpy import int32


async def g(x: int32) -> int32:
    return x * 1000


def side() -> int32:
    return 10


def two(a: int32, b: int32) -> int32:
    return a + b


async def run() -> None:
    t = 0
    # The second argument reads the `t` the first assigns, under an `await`.
    print(two((t := side()), (await g(t)) if t > 5 else -1))  # tpyc: error(/'t' is assigned with ':=' and used in the same statement, where TPy does not fix the order of evaluation; put the assignment and the use in separate statements/)


asyncio.run(run())
