# A `global` writer a function macro or a builder adds to a function is a
# writer like a hand-written one: module-level code narrowing the global
# keeps the None check (and warns), so the write is seen.
import asyncio
from typing import Iterator
from tpy import int32
from globmac import Reset, set_none

g_func: int32 | None = 1
g_method: int32 | None = 1
g_async: int32 | None = 1
g_gen: int32 | None = 1
g_builder: int32 | None = 1


# Free function: the macro adds `global g_func; g_func = None`.
@set_none(name="g_func")
def reset_func() -> None:
    pass


class Owner:
    # Method writer.
    @set_none(name="g_method")
    def reset(self) -> None:
        pass


# Async writer.
@set_none(name="g_async")
async def reset_async() -> None:
    pass


# Generator writer.
@set_none(name="g_gen")
def reset_gen() -> Iterator[int32]:
    yield 1


# A builder terminal emits the writer.
def reset_builder() -> int32:
    trace = Reset()
    result = trace.finish()
    return result


if g_func is not None:
    reset_func()
    try:
        v = g_func + 1  # tpyc: warning(/Potential None access/)
        print("func", v)
    except TypeError:
        print("func TypeError")
if g_method is not None:
    Owner().reset()
    try:
        v = g_method + 1  # tpyc: warning(/Potential None access/)
        print("method", v)
    except TypeError:
        print("method TypeError")
if g_async is not None:
    asyncio.run(reset_async())
    try:
        v = g_async + 1  # tpyc: warning(/Potential None access/)
        print("async", v)
    except TypeError:
        print("async TypeError")
if g_gen is not None:
    for _ in reset_gen():
        pass
    try:
        v = g_gen + 1  # tpyc: warning(/Potential None access/)
        print("generator", v)
    except TypeError:
        print("generator TypeError")
if g_builder is not None:
    reset_builder()
    try:
        v = g_builder + 1  # tpyc: warning(/Potential None access/)
        print("builder", v)
    except TypeError:
        print("builder TypeError")
