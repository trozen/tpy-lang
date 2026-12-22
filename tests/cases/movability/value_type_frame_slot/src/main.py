# An `async def`'s pending return under an awaiting `finally` waits in an
# empty slot when building its holder would run an effectful `__init__`.
import asyncio
from tpy import Own, ValueType, int32
import part_loops


class Noisy(ValueType):
    v: int32

    def __init__(self, v: int32 = 0) -> None:
        print("noisy init", v)
        self.v = v


async def answer() -> Noisy:
    # A value-type pending return held across an awaiting `finally`.
    try:
        await asyncio.sleep(0)
        return Noisy(9)
    finally:
        await asyncio.sleep(0)


class Loud:
    def __init__(self, v: int32 = 0) -> None:
        print("loud init", v)
        self.v = v


async def answer_ref() -> Own[Loud]:
    # A reference-type pending return waits empty too.
    try:
        await asyncio.sleep(0)
        return Loud(7)
    finally:
        await asyncio.sleep(0)


def main() -> None:
    # Run directly: an awaiting caller's frame would build its own Noisy
    # (BUGS.md#frame-local-default-init-runs-user-init).
    f = asyncio.run(answer())
    print("finally", f.v)
    g = asyncio.run(answer_ref())
    g.v += 1
    print("finally ref", g.v)
    part_loops.main()


main()
