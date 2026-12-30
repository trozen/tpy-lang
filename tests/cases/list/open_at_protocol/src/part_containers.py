# A container stays open too: the call reads it, the program then puts a wider
# number into it, and the same object is read again.
import asyncio
from typing import Iterator
from fixtures import rshow, show, size, text

# module level
ms = [1]  # tpyc: type(list[int])
show("module", ms)
ms.append(5000000000)  # tpyc: warning(/promoting variable to int/)
show("module", ms)


def lists() -> None:
    xs = [1, 2]  # tpyc: type(list[int])
    show("list", xs)
    rshow("list", xs)
    size("list", xs)
    print("list", str(xs), repr(xs), f"{xs} {xs!r}", text(xs))
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("list", xs)
    print("list", str(xs), f"{xs}", text(xs))


# the first store of an empty one leaves it open as well
def empty() -> None:
    xs = []  # tpyc: type(list[int])
    xs.append(1)
    show("empty", xs)
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("empty", xs)


# written through another name between the calls
def alias() -> None:
    xs = [1]  # tpyc: type(list[int])
    ys = xs
    show("alias", xs)
    ys.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("alias", xs)


def dicts() -> None:
    d = {"a": 1}  # tpyc: type(dict[str, int])
    show("dict", d)
    print("dict", str(d), f"{d}")
    d["b"] = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("dict", d)


def sets() -> None:
    s = {1}  # tpyc: type(set[int])
    show("set", s)
    print("set", str(s))
    s.clear()
    s.add(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("set", s)


def nested() -> None:
    rows = [[1]]  # tpyc: type(Array[list[int], 1])
    show("rows", rows)
    show("row", rows[0])
    rows[0].append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("rows", rows)
    pairs = [(1, "a")]  # tpyc: type(list[tuple[int, str]])
    show("pairs", pairs)
    show("pair", pairs[0])
    pairs.append((5000000000, "b"))  # tpyc: warning(/promoting variable to int/)
    show("pairs", pairs)


def floats() -> None:
    fs = [1.5]  # tpyc: type(list[float])
    show("floats", fs)
    fs.append(2.5)
    show("floats", fs)


class Reader:
    def read(self) -> None:
        d = {"a": 1}  # tpyc: type(dict[str, int])
        show("method", d)
        d["b"] = 5000000000  # tpyc: warning(/promoting variable to int/)
        show("method", d)


def generator() -> Iterator[int]:
    xs = [1]  # tpyc: type(list[int])
    show("generator", xs)
    yield 1
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("generator", xs)


async def coroutine() -> None:
    xs = [1]  # tpyc: type(list[int])
    show("async", xs)
    await asyncio.sleep(0)
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("async", xs)


def main() -> None:
    lists()
    empty()
    alias()
    dicts()
    sets()
    nested()
    floats()
    Reader().read()
    for v in generator():
        print("yielded", v)
    asyncio.run(coroutine())
