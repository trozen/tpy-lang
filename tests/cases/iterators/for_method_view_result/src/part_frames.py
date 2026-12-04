# The same loop in a generator and in an async body (the resumable frame).
import asyncio
from typing import Iterator
from tpy import int32, String
from fixtures import L, trim_view


def gen(l: L) -> Iterator[int32]:
    # generator body
    for x in l.items():  # tpyc: ok
        yield x * 10


def gen_strip(s: String) -> Iterator[str]:
    # generator body: `.strip()` on a temporary String, and a temporary
    # String argument the result views, kept by the frame across yields
    for c in (s + "  ").strip():  # tpyc: ok
        yield str(c)
    for c in trim_view(s + "  "):  # tpyc: ok
        yield str(c)


async def work(l: L) -> int32:
    t = 0
    # async body
    for x in l.items():  # tpyc: ok
        t += x
    await asyncio.sleep(0)
    return t


async def work_strip(s: String) -> int32:
    n = 0
    # async body: the same two temporaries, kept across an await
    for c in (s + "  ").strip():  # tpyc: ok
        await asyncio.sleep(0)
        n += 1
    for c in trim_view(s + "  "):  # tpyc: ok
        await asyncio.sleep(0)
        n += 1
    return n


async def count_s(s: String) -> int32:
    await asyncio.sleep(0)
    n = 0
    for c in s:
        n += 1
    return n


def main() -> None:
    l = L()
    print("generator:", list(gen(l)))
    print("async:", asyncio.run(work(l)))
    s = String("  abcdefghijklmnopqrstuvwxyz0123456789")
    print("gen_strip:", "".join(gen_strip(s)))
    print("async_strip:", asyncio.run(work_strip(s)))
    # a fresh String argument at a coroutine's String parameter: the frame
    # holds the String by value, so no temporary is seated for it
    print("async_fresh_string:", asyncio.run(count_s(s + "cd")))  # tpyc: ok
