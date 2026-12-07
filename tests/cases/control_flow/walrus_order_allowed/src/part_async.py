# The async position: an `await` in a conditional's arm reads the walrus of
# its test.
import asyncio

from tpy import int32


async def g(x: int32) -> int32:
    return x * 1000


def side() -> int32:
    return 10


async def run() -> None:
    # The arm, with its `await`, runs after the test's store.
    r = (await g(t)) if (t := side()) > 5 else -1  # tpyc: ok
    print("async:", r, t)


def main() -> None:
    asyncio.run(run())
