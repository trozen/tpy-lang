# `X | None` at `Y | None` for numbers X that widen to Y without a check, within
# integers or within floats: accepted at every position, None included.
import asyncio
from typing import Iterator
from tpy import Own, float32, int8, int32, int64, uint8, uint32
import part_classes
import part_containers
import part_generics
import part_list_overloads
import part_overloads
import part_positions
import part_unions


def show(label: str, v: int | None) -> None:
    if v is None:
        print(label, "none")
    else:
        # Out of int64's range, so the payload really is an `int`.
        print(label, v + 10000000000000000000)


# argument: each kind of widening, at the bounds of the source type
def take32(v: int32 | None) -> None:
    print("arg int32", "none" if v is None else str(v))


def take64(v: int64 | None) -> None:
    print("arg int64", "none" if v is None else str(v))


def take_float(v: float | None) -> None:
    print("arg float", "none" if v is None else str(v * 0.5))


def arguments(a: int8 | None, b: uint8 | None, c: uint32 | None,
              d: int32 | None, e: int64 | None, f: float32 | None) -> None:
    take32(a)  # tpyc: ok
    take32(b)  # tpyc: ok
    take64(c)  # tpyc: ok
    take64(d)  # tpyc: ok
    show("arg int", e)  # tpyc: ok
    take_float(f)  # tpyc: ok


# method, constructor, field
class Holder:
    v: int | None

    def __init__(self, v: int | None):
        self.v = v

    def put(self, v: int | None) -> None:
        self.v = v


def holder(p: int32 | None) -> None:
    h = Holder(p)  # tpyc: ok
    show("ctor", h.v)
    h.put(None)
    h.put(p)  # tpyc: ok
    show("method", h.v)
    h.v = None
    h.v = p  # tpyc: ok
    show("field", h.v)


# an owning parameter, a keyword argument
def owned(v: Own[int | None]) -> None:
    h = Holder(None)
    h.v = v
    show("own", h.v)


def positions_of_call(p: int32 | None) -> None:
    owned(p)  # tpyc: ok
    show(label="keyword", v=p)  # tpyc: ok


# generator: its argument and what it yields
def pair(v: int | None, p: int32 | None) -> Iterator[int | None]:
    yield v
    yield p  # tpyc: ok


def generator(p: int32 | None) -> None:
    for x in pair(p, p):  # tpyc: ok
        show("generator", x)


# coroutine: its argument and its result
async def later(v: int | None, p: int32 | None) -> int | None:
    show("coroutine arg", v)
    await asyncio.sleep(0)
    return p  # tpyc: ok


async def coroutine(p: int32 | None) -> None:
    show("coroutine", await later(p, p))  # tpyc: ok


# return, of a variable and of a call's result
def narrow_result(p: int32 | None) -> int32 | None:
    return p


def returned(p: int32 | None) -> int | None:
    return p  # tpyc: ok


def returned_call(p: int32 | None) -> int | None:
    return narrow_result(p)  # tpyc: ok


# a result whose payload is marked owned
def fresh_result(c: bool) -> Own[int32] | None:
    if c:
        return 2147483647
    return None


def fresh() -> None:
    take64(fresh_result(True))  # tpyc: ok
    take64(fresh_result(False))  # tpyc: ok
    v: int64 | None = fresh_result(True)  # tpyc: ok
    print("fresh", "none" if v is None else str(v))


# variable: declared and reassigned
def variable(p: int32 | None) -> None:
    v: int | None = p  # tpyc: ok
    show("declared", v)
    v = None
    v = p  # tpyc: ok
    show("reassigned", v)


# tuple, list and dict literals
def literals(p: int32 | None) -> None:
    t: tuple[int | None, int32] = (p, 1)  # tpyc: ok
    show("tuple", t[0])
    xs: list[int | None] = [p, None]  # tpyc: ok
    show("list", xs[0])
    d: dict[str, int | None] = {"k": p}  # tpyc: ok
    show("dict", d["k"])


# list methods
def methods(p: int32 | None) -> None:
    xs: list[int | None] = []
    xs.append(p)  # tpyc: ok
    xs.insert(0, p)  # tpyc: ok
    print("methods", len(xs), xs.index(p), xs.count(p))  # tpyc: ok
    xs.remove(p)  # tpyc: ok
    show("methods", xs[0])


# elements of the `*args` pack
def pack(*vs: int | None) -> None:
    for v in vs:
        show("pack", v)


def packed(p: int32 | None, q: int | None) -> None:
    pack(p, q)  # tpyc: ok


def each(p: int32 | None) -> None:
    positions_of_call(p)
    holder(p)
    generator(p)
    asyncio.run(coroutine(p))
    show("return", returned(p))
    show("return call", returned_call(p))
    variable(p)
    literals(p)
    methods(p)
    packed(p, 5)


def main() -> None:
    arguments(-128, 255, 4294967295, -2147483648, 9223372036854775807, 1.5)
    arguments(None, None, None, None, None, None)
    each(2147483647)
    each(None)
    fresh()
    part_classes.main()
    part_containers.main()
    part_generics.main()
    part_list_overloads.main()
    part_overloads.main()
    part_positions.main()
    part_unions.main()


main()
