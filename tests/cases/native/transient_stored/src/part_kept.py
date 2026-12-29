# A text literal a binding keeps, handed over in a generator or coroutine, is
# read after the frame is gone: the view must point at the literal itself.
import asyncio
from typing import Iterator
from tpy import Own, StrView, int32, readonly
from tpy.extern import cpp_template, native


@native("std::vector<std::string_view>")
class Bag:
    def __init__(self) -> None: ...

    @native("push_back")
    def add(self, s: StrView) -> None: ...

    @cpp_template("{self}.push_back({0})")
    def add_default(self, s: StrView = "default literal long enough for the heap") -> None: ...

    @cpp_template("{self}.push_back(std::optional<std::string_view>({0}).value())")
    def add_optional(self, s: StrView | None) -> None: ...

    @cpp_template("{self}.push_back(std::get<std::string_view>({0}))")
    def add_union(self, s: StrView | int32) -> None: ...

    @cpp_template("static_cast<int32_t>({self}.size())", transient=True)
    @readonly
    def size(self) -> int32: ...

    @cpp_template("{self}.at(static_cast<size_t>({0}))", transient=True)
    @readonly
    def at(self, i: int32) -> StrView: ...


@cpp_template("{0}.push_back({1})")
def add_free(b: Bag, s: StrView) -> None: ...


@native("std::optional<std::string_view>")
class Holder:
    def __init__(self, s: StrView) -> None: ...

    @cpp_template("{self}.value()", transient=True)
    @readonly
    def get(self) -> StrView: ...


class Wrap:
    h: Holder

    def __init__(self) -> None:
        self.h = Holder("start")


def ident(s: StrView) -> StrView:
    return s


def ident_str(s: str) -> StrView:
    return s


def ident_opt(s: StrView | None) -> StrView:
    if s is None:
        return "none"
    return s


def churn() -> Own[list[str]]:
    """Strings of many sizes, to reuse whatever a dead frame freed."""
    xs = []
    for i in range(80):
        xs.append("Z" * (16 + i))
    return xs


def generator(b: Bag, flag: bool) -> Iterator[int32]:
    # positional
    b.add("positional literal long enough for the heap")
    # keyword
    b.add(s="keyword literal long enough for the heap")
    # the explicit spelling
    b.add(StrView("explicit literal long enough for the heap"))
    yield 1
    # an omitted argument
    b.add_default()
    # an Optional parameter, both spellings
    b.add_optional("optional literal long enough for the heap")
    b.add_optional(StrView("explicit optional literal long enough for the heap"))
    # a union parameter, both spellings
    b.add_union("union literal long enough for the heap")
    b.add_union(StrView("explicit union literal long enough for the heap"))
    # a free binding
    add_free(b, "free function literal long enough for the heap")
    # through a TPy call that returns a view of its argument
    b.add(ident("returned literal long enough for the heap"))
    b.add(ident(StrView("explicit returned literal long enough for the heap")))
    # ... whose parameter is a `str`, both spellings
    b.add(ident_str("str literal long enough for the heap"))
    b.add(ident_str(StrView("explicit str literal long enough for the heap")))
    # ... and an Optional, both spellings
    b.add(ident_opt("through an optional long enough for the heap"))
    b.add(ident_opt(StrView("explicit through an optional long enough for the heap")))
    # a conditional expression, both spellings
    b.add("chosen literal long enough for the heap" if flag else "other")
    b.add(StrView("explicit chosen literal long enough for the heap") if flag
          else StrView("other"))
    yield 2


def constructor(w: Wrap) -> Iterator[int32]:
    # a binding's constructor
    w.h = Holder("constructor literal long enough for the heap")
    yield 1


async def coroutine(b: Bag, w: Wrap) -> None:
    for _ in range(2):
        # in a loop, before a suspension
        b.add("coroutine literal long enough for the heap")
        await asyncio.sleep(0)
    # after the last suspension
    b.add(s=StrView("explicit coroutine literal long enough for the heap"))
    w.h = Holder(s="coroutine constructor literal long enough for the heap")


def main() -> None:
    b = Bag()
    for _ in generator(b, True):
        pass
    first = churn()
    for i in range(b.size()):
        print("kept", b.at(i))
    w = Wrap()
    for _ in constructor(w):
        pass
    second = churn()
    print("kept", w.h.get())
    c = Bag()
    asyncio.run(coroutine(c, w))
    third = churn()
    for i in range(c.size()):
        print("kept", c.at(i))
    print("kept", w.h.get())
    print("kept", len(first) + len(second) + len(third))
