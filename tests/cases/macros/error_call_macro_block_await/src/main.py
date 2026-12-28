# A block awaits nothing the caller did not write as awaited.
import asyncio
from bm import run


async def step() -> None:
    print(1)


async def main() -> None:
    run(step())  # tpyc: error(/call macro 'run' expands to an 'await' outside its arguments/)


asyncio.run(main())
