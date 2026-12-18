# A resumable frame's head declares a deduced parameter as its plain twin's
# head does: a bare marker protocol parameter and a genexpr's protocol capture.
import asyncio
from typing import Iterator
from tpy import int32, Send
from fixtures import Job
import part_marker_methods
import part_genexpr


# generator: the bare `Send` parameter is a `typename T_j`, not a concept
def gen(j: Send) -> Iterator[int32]:  # tpyc: ok
    yield 1


# async def: the same parameter in a coroutine frame
async def agen(j: Send) -> int32:  # tpyc: ok
    await asyncio.sleep(0)
    return 3


# plain function: the twin both frames match
def plain(j: Send) -> int32:  # tpyc: ok
    return 2


def main() -> None:
    job = Job(1)
    for x in gen(job):
        print("gen:", x)
    print("async:", asyncio.run(agen(job)))
    print("plain:", plain(job))
    job.n += 1
    print("free job:", job.n)
    # rvalue arguments: the call names each temporary (an lvalue local that
    # outlives the frame), so the frame borrows it; a bare `Send` gives the
    # body no access to read it after a suspension
    for x in gen(Job(5)):  # tpyc: ok
        print("gen rvalue:", x)
    print("async rvalue:", asyncio.run(agen(Job(6))))  # tpyc: ok
    part_marker_methods.main()
    part_genexpr.main()


main()
