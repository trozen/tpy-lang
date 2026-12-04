# A `for` over a call returning bytes or BytesView iterates its uint8 values,
# admitted by the result type like the other views.
import asyncio
from typing import Iterator
from tpy import BytesView, uint32


class Codec:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def encode(self) -> bytes:
        return self.tag.encode()

    def head(self, b: bytes) -> BytesView:
        return b[0:2]


def make() -> bytes:
    return b"ab"


def head(b: bytes) -> BytesView:
    return b[0:2]


def fnv(s: str) -> uint32:
    h: uint32 = 2166136261
    # builtin method -> bytes
    for c in s.encode():  # tpyc: ok
        h = uint32.wrap_mul(h ^ c, 16777619)
    return h


async def total(c: Codec) -> int:
    t = 0
    # async: method -> BytesView of a temporary bytes argument
    for b in c.head(Codec(c.tag + "?").encode()):  # tpyc: ok
        t += b
    return t


def codes(c: Codec) -> Iterator[int]:
    # generator: method -> bytes on a temporary receiver
    for b in Codec(c.tag + "!").encode():  # tpyc: ok
        yield int(b)


def main() -> None:
    print("bytes_encode:", fnv("tpy"))
    # free function -> bytes
    for b in make():  # tpyc: ok
        print("bytes_fn:", b)
    raw = b"xyz"
    # free function -> BytesView of an argument
    for b in head(raw):  # tpyc: ok
        print("bytes_view_fn:", b)
    c = Codec("hi")
    # method -> bytes
    for b in c.encode():  # tpyc: ok
        print("bytes_method:", b)
    # method -> BytesView of an argument
    for b in c.head(raw):  # tpyc: ok
        print("bytes_view_method:", b)
    # free function -> BytesView of a temporary bytes argument, kept for
    # the loop
    for b in head(make()):  # tpyc: ok
        print("bytes_view_temp:", b)
    print("bytes_gen:", list(codes(c)))
    print("bytes_async:", asyncio.run(total(c)))
