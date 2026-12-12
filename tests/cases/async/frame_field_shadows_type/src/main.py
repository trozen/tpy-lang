# A frame field (a parameter) named like a local type hides it in the frame
# struct, so the frame's holder fields spell that type qualified.
import asyncio
from typing import Iterator
from tpy import int32, Own
import part_alias_record
import part_frame_alias


class CM:
    entered: int32
    def __init__(self) -> None:
        self.entered = 0
    def __enter__(self) -> int32:
        self.entered += 1
        return 2
    def __exit__(self, a, b, c) -> None:
        pass


class P:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v


manager = CM()


def fresh() -> Own[CM]:
    return CM()


def mk(v: int32) -> Own[P]:
    return P(v)


async def value(k: int32) -> int32:
    return k


class Lamp:
    async def read(self, CM: int32) -> int32:
        with manager:  # tpyc: ok -- manager field after param `CM`
            return await value(CM)


class Bulb:
    def CM(self) -> int32:
        return 0

    async def read(self, CM: int32) -> int32:
        with manager:  # tpyc: ok -- same, in a record whose member is `CM`
            return await value(CM)


async def free(CM: int32) -> int32:
    with manager:  # tpyc: ok -- manager field after param `CM`
        return await value(CM)


def gen(CM: int32) -> Iterator[int32]:
    with manager:  # tpyc: ok -- manager field after param `CM`
        yield CM


def gen_owned(CM: int32) -> Iterator[int32]:
    with fresh():  # tpyc: ok -- an owned manager after param `CM`
        yield CM


# A record whose members are named like the types: its frames are structs
# of their own, where no member hides a type, so their holders spell it bare.
class Shade:
    CM: int32
    P: int32

    def __init__(self) -> None:
        self.CM = 1
        self.P = 2

    def gen(self, k: int32) -> Iterator[int32]:
        with fresh():  # tpyc: ok -- owned manager
            yield k + self.CM

    async def read(self, k: int32) -> int32:
        with manager:  # tpyc: ok -- borrowed manager
            return await value(k + self.P)

    async def fin(self, k: int32) -> Own[P]:
        try:  # tpyc: ok -- pending return of a `P`
            await value(k)
            return P(k)
        finally:
            await value(k)

    async def slot(self, k: int32) -> int32:
        p = mk(k)
        await value(k)
        p = mk(k + 1)  # tpyc: ok -- pointer slot of a `P`
        await value(k)
        return p.v


async def run() -> None:
    print("async method:", await Lamp().read(3))
    print("record member:", await Bulb().read(4))
    print("async free:", await free(5))
    s = Shade()
    print("member borrowed with:", await s.read(6))
    print("member pending return:", (await s.fin(7)).v)
    print("member pointer slot:", await s.slot(8))


def main() -> None:
    asyncio.run(run())
    print("generator:", list(gen(6)))
    print("owned with:", list(gen_owned(7)))
    print("member owned with:", list(Shade().gen(8)))
    print("entered:", manager.entered)   # the global manager, not a copy
    part_alias_record.main()
    part_frame_alias.main()


main()
