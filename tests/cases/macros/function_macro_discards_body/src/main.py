# A function macro replacing a body discards its written lines before they are checked,
# as in the hand-written function the macro produces.
import asyncio
from typing import Iterator
from tpy import int32
import part_alias
import part_scope
from bodymac import replace_body


# Free function.
@replace_body(source="return 7")
def free() -> int32:
    x: Unavailable = make()  # tpyc: ok
    return 1


class Holder:
    v: int32

    # Constructor.
    @replace_body(source="self.v = 7")
    def __init__(self) -> None:
        x: Unavailable = make()  # tpyc: ok
        self.v = 1

    # Method.
    @replace_body(source="return self.v + 1")
    def method(self) -> int32:
        x: Unavailable = make()  # tpyc: ok
        return 1


# Generator.
@replace_body(source="yield 7")
def gen() -> Iterator[int32]:
    x: Unavailable = make()  # tpyc: ok
    yield 1


# Async function.
@replace_body(source="return 7")
async def coro() -> int32:
    x: Unavailable = make()  # tpyc: ok
    return 1


def main() -> None:
    print("free", free())
    h = Holder()
    print("ctor", h.v)
    print("method", h.method())
    print("generator", list(gen()))
    print("async", asyncio.run(coro()))
    part_scope.main()
    part_alias.main()


main()
