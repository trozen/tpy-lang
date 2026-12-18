# Marker-typed parameters of a generator method, an async method and a
# coroutine awaited inline.
import asyncio
from typing import Iterator
from tpy import int32, Send, Sync
from fixtures import Job


class Worker:
    def __init__(self, n: int32) -> None:
        self.n = n

    # generator method: a bare `Sync` parameter
    def gm(self, j: Sync) -> Iterator[int32]:  # tpyc: ok
        yield self.n

    # async method: a bare `Send` parameter
    async def am(self, j: Send) -> int32:  # tpyc: ok
        await asyncio.sleep(0)
        return self.n + 1


async def inner(j: Send) -> int32:
    await asyncio.sleep(0)
    return 5


async def outer(job: Job) -> int32:
    # inline await: the awaited frame is built from the marker argument
    return await inner(job)  # tpyc: ok


def main() -> None:
    job = Job(1)
    w = Worker(7)
    for x in w.gm(job):
        print("gen method:", x)
    print("async method:", asyncio.run(w.am(job)))
    print("inline await:", asyncio.run(outer(job)))
    job.n += 1
    print("method job:", job.n)
