# `StrView(...)` as an element of an owning container: the element is the
# owned text, copied from the view as a `StrView` variable is.
import asyncio
from typing import Iterator
from tpy import Array, String, StrView, copy


# each literal is built inside a frame
def generator(flag: bool) -> Iterator[str]:
    # `list[str]`, a conditional of two beside a plain literal
    a: list[str] = [StrView("list"), StrView("then") if flag else StrView("else"), "bare"]
    yield str(a)
    # rebound
    a = [StrView("rebound")]
    yield str(a)
    # `list[String]`
    b: list[String] = [StrView("string")]
    b[0] += "!"
    yield str(b)
    # an Optional element
    c: list[str | None] = [StrView("optional"), None]
    yield str(c)
    # nested
    d: list[list[str]] = [[StrView("inner")], [StrView("second")]]
    yield str(d)
    # a fixed array
    e: Array[str, 2] = [StrView("first"), StrView("last")]
    yield e[0] + e[1]
    # a dict value, Optional
    f: dict[str, str | None] = {"k": StrView("value"), "n": None}
    yield str(f)


async def coroutine(flag: bool) -> None:
    # the same shapes, read after a suspension
    a: list[str] = [StrView("list"), StrView("then") if flag else StrView("else")]
    b: list[String] = [StrView("string")]
    c: list[str | None] = [StrView("optional"), None]
    d: list[list[str]] = [[StrView("inner")]]
    e: Array[str, 2] = [StrView("first"), StrView("last")]
    f: dict[str, str | None] = {"k": StrView("value")}
    await asyncio.sleep(0)
    print("coroutine", a, b, c, d, e[0], e[1], f)
    a = [StrView("rebound")]
    await asyncio.sleep(0)
    print("coroutine", a)


# a view of the caller's text, wrapped or copied, in a plain function
def function(v: StrView) -> None:
    a: list[str] = [StrView(v)]
    b: list[str] = [copy(v)]
    c: list[String] = [v]
    c[0] += "!"
    print("function", a, b, c, v)


def main() -> None:
    for s in generator(True):
        print("generator", s)
    asyncio.run(coroutine(False))
    function("text")
