# main.py's closed generic protocol calls (`Sink[str]`, `Sink[Rec]`) at the
# other positions: a method, a generator, an async body and a nested def.
# Each passes the caller's record itself: the callee's write shows in the
# caller, and the caller's write after the call shows in the next callee.
import asyncio
from typing import Iterator, Protocol


class Rec:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Sink[T](Protocol):
    def put(self, x: T | None) -> int: ...


class Text:
    def put(self, x: str | None) -> int:
        return -1 if x is None else len(x)


class Bump:
    def put(self, x: Rec | None) -> int:
        if x is None:
            return -1
        x.n += 1
        return x.n


class Holder:
    def __init__(self) -> None:
        pass

    def via(self, s: Sink[str], t: Sink[Rec], x: str | None, r: Rec) -> int:
        # Method position.
        return s.put(x) + t.put(r)  # tpyc: ok


def gen(s: Sink[str], t: Sink[Rec], x: str | None, r: Rec) -> Iterator[int]:
    # Generator position.
    yield s.put(x)  # tpyc: ok
    yield t.put(r)  # tpyc: ok


async def run(s: Sink[str], t: Sink[Rec], x: str | None, r: Rec) -> int:
    # Async position.
    return s.put(x) + t.put(r)  # tpyc: ok


def nested(s: Sink[str], t: Sink[Rec], x: str | None, r: Rec) -> int:
    def inner() -> int:
        # Nested-def position.
        return s.put(x) + t.put(r)  # tpyc: ok
    return inner()


def main() -> None:
    t = Text()
    b = Bump()
    r = Rec(1)
    m = Holder().via(t, b, "ab", r)
    n1 = r.n
    r.n += 10
    print("method:", m, n1)
    g = list(gen(t, b, "abc", r))
    n2 = r.n
    r.n += 10
    print("generator:", g, n2)
    a = asyncio.run(run(t, b, None, r))
    n3 = r.n
    r.n += 10
    print("async:", a, n3)
    k = nested(t, b, "x", r)
    print("nested:", k, r.n)
