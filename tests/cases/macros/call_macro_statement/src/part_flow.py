# Void call-macro statements inside control-flow and resumable positions.
import asyncio
from typing import Iterator

from fixtures import Neg, sink
from stmt_macros import log
from tpy import error_return


class Ctx:
    def __enter__(self) -> "Ctx":
        return self

    def __exit__(self, et, ev, tb) -> None:
        pass


def gen() -> Iterator[int]:
    # generator, on both sides of the suspension
    log("generator: before yield")  # tpyc: ok
    yield 1
    log("generator: after yield")  # tpyc: ok


async def coro() -> None:
    # async, on both sides of the suspension
    log("async: before await")  # tpyc: ok
    await asyncio.sleep(0)
    log("async: after await")  # tpyc: ok


@error_return(Neg)
def checked(n: int) -> int:
    # @error_return body
    log("error_return body: checking")  # tpyc: ok
    if n < 0:
        raise Neg()
    return n


def pick(n: int) -> None:
    match n:
        case 1:
            # match arm
            log("match: one")  # tpyc: ok
        case _:
            log("match: other")  # tpyc: ok


def main() -> None:
    with Ctx():
        # context-manager body
        log("with: body")  # tpyc: ok
    try:
        # try / finally
        log("try: body")  # tpyc: ok
    finally:
        log("finally: body")  # tpyc: ok
    pick(1)
    pick(2)

    def inner() -> None:
        # closure
        log("closure: body")  # tpyc: ok
    inner()
    for _ in gen():
        pass
    asyncio.run(coro())
    try:
        r = checked(1)
        print("error_return body:", r)
    except Neg:
        print("error_return body: neg")
