# The star's `TimeoutError`, over the builtin exception, in every position a
# type or a call names it.
import asyncio
from typing import Iterator
from tpy import ReturnException, error_return, int32
from kept import *
from fixtures import *

# module-level statement
shared: TimeoutError = TimeoutError(1)
shared.v += 1


# constructor and method
class Owner:
    step: int32

    def __init__(self, seen: TimeoutError) -> None:
        self.step = 2
        seen.v += 1

    def bump(self, t: TimeoutError) -> None:
        t.v += self.step


# union alias: `None`, or an arm that is a type whatever the star brings, makes
# the statement an alias
Maybe = TimeoutError | None
Either = TimeoutError | int32


def late(m: Maybe, e: Either) -> None:
    if m is not None:
        m.v += 1
    if isinstance(e, TimeoutError):
        e.v += 1


# generator
def each(ts: list[TimeoutError]) -> Iterator[TimeoutError]:
    for t in ts:
        yield t


# async function
async def later(t: TimeoutError) -> None:
    await asyncio.sleep(0)
    t.v += 1


class Refused(Exception, ReturnException):
    pass


# `@error_return` body
@error_return(Refused)
def checked(t: TimeoutError) -> int32:
    if t.v < 0:
        raise Refused()
    held: TimeoutError = t
    held.v += 1
    return held.v


# `match` arm and `isinstance`
def kind(x: TimeoutError | Guard) -> str:
    if isinstance(x, TimeoutError):
        x.v += 1
    match x:
        case TimeoutError():
            return "class of the star"
        case _:
            return "other class of the star"


def main() -> None:
    print("module level:", shared.v)
    ts = [TimeoutError(1)]
    t = ts[0]
    Owner(t).bump(t)
    print("constructor, method:", t.v)
    for x in each(ts):
        x.v += 1
        print("generator:", x.v)
    late(t, t)
    print("union alias:", t.v)
    asyncio.run(later(t))
    print("async:", t.v)
    try:
        print("error_return:", checked(t))
    except Refused:
        print("refused")
    print("match:", kind(t), t.v, kind(Guard(1)))
    # comprehension
    made = [TimeoutError(v) for v in [1, 2]]
    made[0].v += 5
    print("comprehension:", [m.v for m in made])

    # closure
    def raise_by(other: TimeoutError) -> None:
        other.v += t.v

    raise_by(made[1])
    print("closure:", made[1].v)
    # `with` and `try` / `finally`
    try:
        guard = Guard(1)
        with guard as g:
            g.v += 1
    finally:
        last: TimeoutError = t
        last.v += 1
    print("with, finally:", guard.held.v, t.v)
