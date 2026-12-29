# `StrView("text")` kept past the frame that built it views the literal; where
# nothing keeps the view it is a `str` value. `StrView(x)` of a value keeps x's text.
import asyncio
from typing import Any, Iterator, TypedDict
from tpy import Own, StrView, int32

import part_elements
import part_user


class Views(list[StrView]):
    pass


class Row(TypedDict):
    s: str


class Rec:
    name: str

    def __init__(self) -> None:
        self.name = "field text long enough for the heap"


def ident(s: StrView) -> StrView:
    return s


def churn() -> Own[list[str]]:
    """Strings of many sizes, to reuse whatever a dead frame freed."""
    xs = []
    for i in range(80):
        xs.append("Z" * (16 + i))
    return xs


# generator: the list outlives the frame
def generator(xs: Views) -> Iterator[int32]:
    xs.append(StrView("generator literal long enough for the heap"))  # tpyc: ok
    xs.append("bare literal long enough for the heap")
    # through a call that returns a view of its argument, and inserted
    xs.append(ident("returned literal long enough for the heap"))
    xs.insert(0, StrView("inserted literal long enough for the heap"))
    yield 1


# coroutine: appended after a suspension
async def coroutine(xs: Views) -> None:
    await asyncio.sleep(0)
    xs.append(StrView("coroutine literal long enough for the heap"))  # tpyc: ok


def name() -> str:
    return "returned text long enough for the heap"


# sources that are no literal: a call result, a field, an element
def sources(r: Rec, ys: list[str]) -> None:
    v = StrView(name())
    f = StrView(r.name)
    e = StrView(ys[0])
    fillers = churn()
    print("sources", v, "|", f, "|", e, len(fillers))


def text_of(x: Any) -> str:
    if isinstance(x, str):
        return "str " + str(x)
    return "other"


# a view owns nothing: the literal's own view is returned
def returned() -> Own[StrView]:
    return StrView("returned")


# where no view is kept `StrView("text")` is a `str` value like any other
def values(flag: bool) -> None:
    # an `Any` parameter and element
    ys: list[Any] = []
    ys.append(StrView("element"))
    print("any", text_of(StrView("argument")), len(ys), ys[0],
          text_of(ys[0]))
    print("own", returned())
    # a TypedDict's `str` field, direct and chosen
    row = Row(s=StrView("row"))
    chosen = Row(s=StrView("then") if flag else StrView("else"))
    print("field", row["s"], chosen["s"])
    # a `list[str]` element keeps the text past a NUL
    ls: list[str] = []
    ls.append(StrView("a\0b"))
    print("nul", len(ls[0]))


def main() -> None:
    xs = Views()
    for _ in generator(xs):
        pass
    asyncio.run(coroutine(xs))
    fillers = churn()
    # read once both frames are gone
    for x in xs:
        print("kept", x)
    print("kept", len(fillers))
    values(True)
    part_elements.main()
    part_user.main(churn())
    sources(Rec(), ["element text long enough for the heap"])


main()
