# A record whose member hides a class: its generator / async factories print
# in the record's shadow context, spelling local classes qualified (aliasing).
import asyncio
from typing import Iterator
from tpy import int32
import part_nested
import part_enum_adapter


# The class Paint's member hides (local: an imported class is spelled
# qualified everywhere).
class Shade:
    def __init__(self, v: int32) -> None:
        self.v = v


# A second local class, which no member hides.
class Other:
    def __init__(self, n: int32) -> None:
        self.n = n


class Paint:
    # generator, borrowed-tuple parameter
    def gen_tuple(self, t: tuple[Shade, int32]) -> Iterator[int32]:  # tpyc: ok
        yield t[0].v + t[1]
        yield t[0].v + t[1]

    # generator, plain reference parameter
    def gen_plain(self, s: Shade) -> Iterator[int32]:  # tpyc: ok
        yield s.v
        s.v += 1
        yield s.v

    # generator, Optional parameter with a default
    def gen_opt(self, o: Shade | None = None) -> Iterator[int32]:  # tpyc: ok
        if o is not None:
            o.v += 5
            yield o.v
        else:
            yield -1

    # generator taking a second local class, qualified in the same context
    def gen_other(self, o: Other) -> Iterator[int32]:  # tpyc: ok
        o.n += 1
        yield o.n

    # async method taking the second local class
    async def aother(self, o: Other) -> int32:  # tpyc: ok
        await asyncio.sleep(0)
        o.n += 10
        return o.n

    # async method
    async def amethod(self, s: Shade) -> int32:  # tpyc: ok
        await asyncio.sleep(0)
        s.v += 100
        return s.v

    # The member hiding class `Shade` inside Paint's C++ scope.
    def Shade(self) -> int32:
        return 7


async def run_async(p: Paint, s: Shade) -> None:
    got = await p.amethod(s)
    print("async:", got, s.v)
    o = Other(1)
    got = await p.aother(o)
    # The frame wrote the caller's object.
    print("async other:", got, o.n)


def main() -> None:
    p = Paint()
    s = Shade(2)
    for x in p.gen_tuple((s, 1)):
        print("gen tuple:", x)
        s.v = 10
    s.v = 2
    for x in p.gen_plain(s):
        print("gen plain:", x)
    print("gen plain after:", s.v)
    for x in p.gen_opt():
        print("gen opt default:", x)
    for x in p.gen_opt(s):
        print("gen opt:", x, s.v)
    asyncio.run(run_async(p, s))
    o = Other(4)
    for x in p.gen_other(o):
        print("gen other:", x)
    # The frame wrote the caller's object.
    print("gen other after:", o.n)
    print("member:", p.Shade())
    part_nested.main()
    part_enum_adapter.main()


main()
