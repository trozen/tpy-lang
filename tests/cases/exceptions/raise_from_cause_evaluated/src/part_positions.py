# The cause runs at every position a raise stands in: method, constructor,
# generator, async (an awaited cause and a plain one), closure, match arm,
# try/finally, with body.
from typing import Iterator
from tpy import int32
from fixtures import Loud, note
import asyncio
import part_error_return


class Holder:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def fail(self) -> None:
        raise Loud("method") from Loud(note("method cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


class Ctor:
    n: int32

    def __init__(self, n: int32) -> None:
        if n > 0:
            raise Loud("ctor") from Loud(note("ctor cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
        self.n = n


def gen() -> Iterator[int32]:
    yield 1
    raise Loud("generator") from Loud(note("generator cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


async def later() -> str:
    print("  awaited cause runs")
    return "awaited"


async def co() -> int32:
    await asyncio.sleep(0)
    raise ValueError("async") from RuntimeError(await later())  # tpyc: warning(/the cause is evaluated but not attached/)


async def co_plain() -> int32:
    # A cause that runs code after a suspension: the held object stays in
    # the frame's statement, never across an await.
    await asyncio.sleep(0)
    raise Loud("async plain") from Loud(note("async plain cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


class Guard:
    def __enter__(self) -> "Guard":
        print("  enter")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        print("  exit")


def with_body() -> None:
    with Guard():
        raise Loud("with") from Loud(note("with cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


def closure() -> None:
    def inner() -> None:
        raise Loud("closure") from Loud(note("closure cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    inner()


def match_arm(k: int32) -> None:
    match k:
        case 1:
            raise Loud("match") from Loud(note("match cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
        case _:
            pass


def try_finally() -> None:
    try:
        raise Loud("try") from Loud(note("try cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    finally:
        print("  finally runs")


def main() -> None:
    try:
        Holder().fail()
    except Loud as e:
        print("method: caught", e.tag)
    try:
        Ctor(1)
    except Loud as e:
        print("ctor: caught", e.tag)
    try:
        for v in gen():
            print("generator: yielded", v)
    except Loud as e:
        print("generator: caught", e.tag)
    try:
        asyncio.run(co())
    except ValueError as e:
        print("async: caught", e)
    try:
        asyncio.run(co_plain())
    except Loud as e:
        print("async plain: caught", e.tag)
    try:
        with_body()
    except Loud as e:
        print("with: caught", e.tag)
    try:
        closure()
    except Loud as e:
        print("closure: caught", e.tag)
    try:
        match_arm(1)
    except Loud as e:
        print("match: caught", e.tag)
    try:
        try_finally()
    except Loud as e:
        print("try/finally: caught", e.tag)
    part_error_return.main()
