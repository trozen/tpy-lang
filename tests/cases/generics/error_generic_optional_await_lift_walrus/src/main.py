# A walrus over an awaited `T | None` inside a call binds the generic frame
# local through the await's lifted temporary, which holds no trait form of
# its own: refused as master refuses it
# (BUGS.md#generic-optional-frame-local-const).
import asyncio
from asyncio import Future
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def empty[T](o: T | None) -> bool:
    return o is None


# The refusal names the coroutine, whose frame holds the local.
async def consume[T](f: Future[T | None]) -> bool:  # tpyc: error(/res.local_storage/)
    b = empty(m := await f)  # the walrus over the lifted await
    return b and m is None


async def run() -> bool:
    f: Future[P | None] = Future[P | None]()
    f.set_result(P(3))
    return await consume(f)


def main() -> None:
    print(asyncio.run(run()))


main()
