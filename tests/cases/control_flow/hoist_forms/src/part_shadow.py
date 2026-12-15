# Slots declared ahead whose name hides a type spelling: a local named like
# its type (plain hoist, @error_return bind, walrus target), a local named
# like an imported union alias, a field named like its type; and an async
# frame's array result.
import asyncio
from tpy import Array, int32, ValueType, Own, error_return
from part_placeholders import Bad, Noisy, NoisyOr


# Defined here, so a slot named `Shade` in this module would hide the bare
# type spelling.
class Shade(ValueType):
    n: int32

    # side-effect free: a placeholder may run it once more than CPython
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


def make_noisy(n: int32) -> Noisy:
    return Noisy(n)


def local_named_like_type(c: bool) -> None:
    # a hoisted local named like its type
    if c:
        Noisy = make_noisy(30)  # tpyc: ok
    else:
        Noisy = make_noisy(31)
    print("shadow hoist", Noisy.n)


@error_return(Bad)
def make_shade_er(n: int32) -> Shade:
    if n < 0:
        raise Bad
    return Shade(n)


@error_return(Bad)
def er_named_like_type(n: int32) -> int32:
    # an @error_return bind of a local named like its same-module type
    Shade = make_shade_er(n)  # tpyc: ok
    return Shade.n


def make_noisy_or(c: bool) -> NoisyOr:
    if c:
        return Noisy(35)
    return 36


def local_named_like_alias(c: bool) -> None:
    # a hoisted local named like the imported union alias it holds
    if c:
        NoisyOr = make_noisy_or(c)  # tpyc: ok
    else:
        NoisyOr = make_noisy_or(c)
    print("shadow alias", isinstance(NoisyOr, Noisy))


def make_shade(n: int32) -> Shade:
    return Shade(n)


def walrus_named_like_type(c: bool) -> None:
    # a walrus target named like its type
    if c and (Shade := make_shade(37)).n > 0:  # tpyc: ok
        print("shadow walrus", Shade.n)


class ShadeHolder(ValueType):
    Shade: Shade

    def __init__(self, n: int32 = 0) -> None:
        self.Shade = Shade(n)


def field_named_like_type(c: bool) -> None:
    # a hoisted record whose field is named like its type
    if c:
        h = ShadeHolder(38)  # tpyc: ok
    else:
        h = ShadeHolder(39)
    print("shadow field", h.Shade.n)


# Its `__init__` takes an argument: an array of a type whose zero-argument
# `__init__` is its explicit default constructor cannot be brace-initialized
# (BUGS.md#aggregate-brace-init-explicit-default-ctor).
class Cell(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


async def build_cells(n: int32) -> Own[Array[Cell, 2]]:
    # the frame's result slot is an array placeholder
    try:
        await asyncio.sleep(0)
        return [Cell(n), Cell(n + 1)]  # tpyc: ok
    finally:
        await asyncio.sleep(0)


async def run_cells() -> None:
    a = await build_cells(34)
    print("async array", a[0].n, a[1].n)


def main(c: bool) -> None:
    local_named_like_type(c)
    try:
        v = er_named_like_type(32 if c else -1)
        print("shadow error_return", v)
    except Bad:
        print("shadow error_return bad")
    local_named_like_alias(c)
    walrus_named_like_type(c)
    field_named_like_type(c)
    asyncio.run(run_cells())
