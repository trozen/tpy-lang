# Records with a member named like a module class. `Paint`'s closures name
# the class itself; `Outer.Inner`'s name another one.
from typing import Callable, Iterator
from tpy import int32, Fn, Own


class Shade:
    def __init__(self, n: int32) -> None:
        self.n = n


class Tone:
    def __init__(self, n: int32) -> None:
        self.n = n


def set_to(s: Shade, n: int32) -> int32:
    s.n = n
    return n


def build(n: int32) -> Own[Shade]:
    return Shade(n)


def apply(f: Fn[[Shade], int32], s: Shade) -> int32:
    return f(s)


def apply_std(f: Callable[[list[Shade]], int32], ss: list[Shade]) -> int32:
    return f(ss)


def grow(ss: list[Shade]) -> int32:
    ss.append(Shade(0))
    return len(ss)


class Paint:
    Shade: int32
    k: int32

    def __init__(self, s: Shade) -> None:
        self.Shade = 1
        self.k = apply(lambda q: set_to(q, 5), s)

    def method(self, s: Shade) -> int32:
        def take(q: Shade) -> int32:
            q.n += 1
            return q.n

        def make(n: int32) -> Own[Shade]:
            return Shade(n)

        f: Callable[[Shade], int32] = lambda z: set_to(z, z.n + 1)
        n = take(s)
        n += f(s)
        return n + make(2).n

    def walk(self, s: Shade, ss: list[Shade]) -> Iterator[int32]:
        yield apply(lambda q: set_to(q, 11), s)
        yield apply_std(lambda q: grow(q), ss)

    async def wait(self, s: Shade) -> int32:
        def take(q: Shade) -> int32:
            q.n += 1
            return q.n

        n = take(s)
        return n + apply(lambda q: set_to(q, 20), s)


def made(k: int32, log: list[str]) -> Iterator[int32]:
    # A frame member's parameter hides the class it returns through `finally`.
    def make(Shade: int32) -> Own[Shade]:
        try:
            return build(Shade)
        finally:
            log.append("made")

    yield make(k).n


class Outer:
    Shade: int32

    def __init__(self) -> None:
        self.Shade = 1

    class Inner:
        f: Callable[[Tone], int32]

        def __init__(self, o: Tone) -> None:
            self.f = lambda z: z.n

        def use(self, o: Tone) -> int32:
            def take(q: Tone) -> int32:
                q.n += 1
                return q.n

            n = take(o)
            return n + self.f(o)
