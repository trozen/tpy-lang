# Versions of one function: the argument stays open where those that may take
# it declare one parameter, and its open and annotated form pick the same one.
from typing import Iterable, Iterator, Protocol, Sized
from tpy import Array, Ptr, Stringable, dispatch, int32, int64, readonly


# the versions a writer of any value has
@dispatch
def write(x: str) -> None:
    print("write str", x)


@dispatch
def write(x: bytes) -> None:
    print("write bytes", x)


@dispatch
def write(x: bool) -> None:
    print("write bool", x)


@dispatch
def write(x: readonly[Stringable]) -> None:
    print("write any", str(x))


# versions that differ in the number of their parameters only
@dispatch
def arity(x: readonly[Stringable]) -> None:
    print("arity one", str(x))


@dispatch
def arity(x: readonly[Stringable], n: int32) -> None:
    print("arity two", str(x), n)


# no number meets the protocol, so nothing is left to choose for one
@dispatch
def number(x: int32) -> None:
    print("number", x)


@dispatch
def number(x: Iterable[str]) -> None:
    print("texts")


# a dict's version cannot take a list
@dispatch
def table(x: readonly[Stringable]) -> None:
    print("table any", str(x))


@dispatch
def table(x: readonly[dict[str, str]]) -> None:
    print("table dict", len(x))


# no list literal is stored as a pointer
@dispatch
def pointed(x: readonly[Stringable]) -> None:
    print("pointed general", str(x))


@dispatch
def pointed(x: Ptr[list[int]]) -> None:
    print("pointed list")


# the winner decides where no version would leave the list open
@dispatch
def wide(x: readonly[list[int64]]) -> None:
    print("wide list", len(x))


@dispatch
def wide(x: str) -> None:
    print("wide str", x)


# the protocols differ, and each leaves the type open
@dispatch
def apart(x: readonly[Sized], n: int32) -> None:
    print("apart sized", len(x))


@dispatch
def apart(x: readonly[Stringable], n: str) -> None:
    print("apart text", str(x))


# a method's versions
class Log:
    lines: list[str]

    def __init__(self) -> None:
        self.lines = []

    @dispatch
    def put(self, x: str) -> None:
        self.lines.append(x)

    @dispatch
    def put(self, x: readonly[Stringable]) -> None:
        self.lines.append("<" + str(x) + ">")


# a value behind a protocol has no text, so only the other version takes it
class Next(Protocol):
    def __next__(self) -> int32: ...


class Numbers(Iterator[int32], Protocol):
    pass


@dispatch
def cursor(x: Next, n: readonly[Stringable]) -> str:
    return "next"


@dispatch
def cursor(x: readonly[Stringable], n: int32) -> str:
    return "text"


def through(x: Iterator[int32]) -> None:
    print("cursor", cursor(x, 1))


def twice(x: Numbers) -> None:
    print("cursor", cursor(x, 1))
    through(x)


def open_forms() -> None:
    i = 1  # tpyc: type(int)
    write(i)
    arity(i)
    arity(i, 2)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    write(i)
    arity(i)
    xs = [1]  # tpyc: type(list[int])
    write(xs)
    arity(xs)
    arity(xs, 2)
    table(xs)
    pointed(xs)
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    write(xs)
    arity(xs)
    table(xs)
    pointed(xs)
    ys = [1]  # tpyc: type(list[int])
    apart(ys, 1)
    apart(ys, "a")
    ys.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    apart(ys, 1)
    apart(ys, "a")
    ws = [1]  # tpyc: type(list[int64])
    wide(ws)
    ws.append(7)
    wide(ws)


def methods() -> None:
    log = Log()
    i = 1  # tpyc: type(int)
    xs = [1]  # tpyc: type(list[int])
    log.put(i)
    log.put(x=i)
    log.put(x=xs)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    log.put(x=i)
    log.put(xs)
    log.put(x="text")
    print("methods", log.lines)


def annotated_forms() -> None:
    i: int = 1
    write(i)
    arity(i)
    arity(i, 2)
    i = 5000000000
    write(i)
    arity(i)
    xs: list[int] = [1]
    write(xs)
    arity(xs)
    arity(xs, 2)
    table(xs)
    pointed(xs)
    xs.append(5000000000)
    write(xs)
    arity(xs)
    table(xs)
    pointed(xs)
    ys: list[int] = [1]
    apart(ys, 1)
    apart(ys, "a")
    ys.append(5000000000)
    apart(ys, 1)
    apart(ys, "a")
    ws: list[int64] = [1]
    wide(ws)
    ws.append(7)
    wide(ws)


def main() -> None:
    open_forms()
    annotated_forms()
    methods()
    write("a")
    write(True)
    write(b"b")
    n = 1  # tpyc: type(int)
    number(n)
    n = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("number", n)
    number(["a"])
    it = iter([7])
    twice(it)
