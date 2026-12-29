# The package's name, over its submodule, read in each kind of body.
import asyncio
import dataclasses as dc
from dataclasses import dataclass, field
from typing import Callable

import far
import kit
import opts
import tools
from tpy import int32


# A class decorator.
@tools.sub  # tpyc: ok
class Decorated:
    n: int = 3


class Reader:
    # A field annotation, in the class body.
    c: kit.C

    # The constructor.
    def __init__(self) -> None:
        self.c = kit.C(1)

    # A method.
    def read(self) -> str:
        return far.sub.who()

    # A property, in an f-string.
    @property
    def shown(self) -> str:
        return f"<{far.sub.who()}>"


# The methods of a context manager.
class Scope:
    def __enter__(self) -> str:
        return far.sub.who()

    def __exit__(self, kind, value, trace) -> None:
        pass


# A parameter default.
def default(n: int32 = far.sub.LIMIT) -> int32:
    return n


def call(read: Callable[[], str]) -> str:
    return read()


# A nested def.
def nested() -> str:
    def inner() -> str:
        return far.sub.who()
    return inner()


# A `match` arm.
def arm(c: kit.C) -> str:
    match c.n:
        case 1:
            return far.sub.who()
        case _:
            return "none"


# An `async def`.
async def later() -> str:
    await asyncio.sleep(0)
    return far.sub.who()


# A field named like the module whose `field` is called above it.
@dc.dataclass
class Entry:
    value: int32 = dc.field(default=7)  # tpyc: ok
    dc: int32 = 0


# A field named like the function its own class calls above it.
@dataclass
class Bare:
    value: int32 = field(default=8)  # tpyc: ok
    field: int32 = 0


def main() -> None:
    r = Reader()
    r.c.n += 1
    print("constructor", r.c.n, "method", r.read(), "property", r.shown)
    # A lambda.
    print("lambda", call(lambda: far.sub.who()), "nested", nested(), "default", default())
    # A comprehension.
    print("comprehension", [far.sub.who() for _ in range(2)])
    # The body of a `with`.
    with Scope() as held:
        print("with", held, far.sub.who())
    print("match", arm(kit.C(1)), "async", asyncio.run(later()))
    print("decorator", Decorated())
    print("field", Entry().value, "parameter", opts.read(opts.Factory()))
    print("bare field", Bare().value)
