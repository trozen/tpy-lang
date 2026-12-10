# Sibling if/else arms of a generator and of a coroutine each first-bind the
# same name by a walrus over a fresh Optional: each arm declares its own
# binding, as the plain function with the same body does, so each site fills
# its own slot.
import asyncio
from typing import Iterator, Optional
from tpy import Own, nocopy


@nocopy
class P:
    def __init__(self, v: int) -> None:
        self.v = v


def mko(v: int) -> Own[Optional[P]]:
    if v > 0:
        return P(v)
    return None


def sibling_arms(a: bool) -> Iterator[int]:  # tpyc: ok
    if a:
        # The arm's walrus declares `q`, read past the suspension.
        if (q := mko(1)) is not None:
            yield q.v
            q.v += 10
            yield q.v + 1
    else:
        if (q := mko(2)) is not None:
            yield q.v + 100
            q.v += 10
            yield q.v + 101


async def sibling_arms_async(a: bool) -> Own[list[int]]:  # tpyc: ok
    out: list[int] = []
    if a:
        # The same arms in a coroutine, the read past an await.
        if (q := mko(1)) is not None:
            await asyncio.sleep(0)
            q.v += 10
            out.append(q.v + 1)
    else:
        if (q := mko(2)) is not None:
            await asyncio.sleep(0)
            q.v += 10
            out.append(q.v + 101)
    return out


def main() -> None:
    print("sibling_arms", list(sibling_arms(True)), list(sibling_arms(False)))
    print("sibling_arms async", asyncio.run(sibling_arms_async(True)),
          asyncio.run(sibling_arms_async(False)))
