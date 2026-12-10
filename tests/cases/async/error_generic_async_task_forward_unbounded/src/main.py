# A generic async forward of a task's open tuple payload is refused at every
# instantiation: at a reference `T` the payload would point into the task.
# `T: ValueType` is the spelling that compiles (async/async_tuple_payload).
import asyncio
from tpy import int32


async def solo[T](x: T) -> tuple[T, int32]:
    await asyncio.sleep(0)
    return (x, 1)


async def task_fwd[T](x: T) -> tuple[T, int32]:
    tk = asyncio.create_task(solo(x))
    # The subject: the awaited payload lives in the task.
    return await tk  # tpyc: error(/Cannot return this tuple/)


async def main() -> None:
    print(await task_fwd(3))


asyncio.run(main())
