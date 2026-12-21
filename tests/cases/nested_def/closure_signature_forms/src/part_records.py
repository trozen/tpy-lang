# Closures in a record's bodies, where a member may hide a type their
# signature names.
import asyncio
from typing import Callable
from tpy import int32, Fn
from fixtures import Other
from part_shades import Outer, Paint, Shade, Tone, made


def apply(f: Fn[[Other], int32], o: Other) -> int32:
    return f(o)


def set_to(o: Other, n: int32) -> int32:
    o.n = n
    return n


class Keeper:
    get: Callable[[Other], int32]
    got: int32
    name: str

    def __init__(self, o: Other, name: str) -> None:
        # A lambda in the member initializer list, a nested def in the body.
        self.get = lambda q: set_to(q, q.n + 1)

        def up(s: str) -> str:
            s = s + "!"
            return s

        def take(q: Other) -> int32:
            q.n += 1
            return q.n

        self.name = up(name)
        self.got = take(o)

    def method(self, o: Other) -> int32:
        def take(q: Other) -> int32:
            q.n += self.got
            return q.n

        n = take(o)
        return n + apply(lambda q: set_to(q, 2), o)


def main() -> None:
    o = Other(1)
    k = Keeper(o, "k")
    print("ctor", k.get(o), k.got, k.name, o.n)
    print("method", k.method(o), o.n)

    s = Shade(4)
    p = Paint(s)
    print("shadowed ctor", p.k, s.n)
    print("shadowed method", p.method(s), s.n)
    shades = [Shade(5)]
    print("shadowed generator", list(p.walk(s, shades)), s.n, len(shades))
    print("shadowed async", asyncio.run(p.wait(s)), s.n)
    log: list[str] = []
    print("shadowed finally", list(made(3, log)), log)
    t = Tone(6)
    print("shadowed outer", Outer.Inner(t).use(t), t.n)
