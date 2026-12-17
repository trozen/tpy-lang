# Defaults of defs a macro builds or makes a generator render as their hand-written
# twins' do, once the expanded body is known.
from typing import Iterator
from tpy import ValueType, int32
from genmac import add_defaulted, drop_yield, yield_x


class Source:
    def __init__(self, base: int32) -> None:
        self.base = base

    # Made a generator by its macro; the default lands in a union member.
    @yield_x
    def pick(self, x: int32 | str = 4) -> Iterator[int32 | str]:  # tpyc: ok
        pass

    # The hand-written twin.
    def pick_twin(self, x: int32 | str = 4) -> Iterator[int32 | str]:
        yield x
        yield x


@yield_x
def free_pick(x: int32 | str = "s") -> Iterator[int32 | str]:  # tpyc: ok
    pass


# A macro removes the yield from a def with a default: a plain function,
# whose default renders as the hand-written one's.
@drop_yield
def free_unpick(x: int32 | str = 6) -> int32 | str:  # tpyc: ok
    yield x
    return x


class Unpick:
    @drop_yield
    def unpick(self, x: int32 | str = "u") -> int32 | str:  # tpyc: ok
        yield x
        return x


# A class defined twice: the first definition's method and its default
# are superseded, the second's is called.
class Twice:
    def m(self, x: int32 = 1) -> int32:
        return x


class Twice:
    def m(self, x: int32 = 2) -> int32:
        return x


# A static and an instance method a class macro builds, each with a
# default; beside them the hand-written twins.
@add_defaulted
class Built:  # tpyc: ok
    def __init__(self, base: int32) -> None:
        self.base = base


class BuiltTwin:
    def __init__(self, base: int32) -> None:
        self.base = base

    @staticmethod
    def scaled(x: int32 = 3) -> int32:
        return x * 2

    def plus(self, d: int32 = 5) -> int32:
        return self.base + d


class Point(ValueType):
    def __init__(self, x: int32 = 1, y: int32 = 2) -> None:
        self.x = x
        self.y = y

    def moved(self, dx: int32 = 10) -> 'Point':
        return Point(self.x + dx, self.y)


def main() -> None:
    s = Source(0)
    print("defaults_macro_gen", list(s.pick()), list(s.pick("a")))
    print("defaults_twin_gen", list(s.pick_twin()), list(s.pick_twin("a")))
    print("defaults_free_gen", list(free_pick()), list(free_pick(7)))
    p = Point()
    q = p.moved()
    print("defaults_value_type", p.x, p.y, q.x, q.y)
    a = free_unpick()
    b = free_unpick("a")
    c = Unpick().unpick()
    d = Unpick().unpick(3)
    print("defaults_yield_removed", a, b, c, d)
    print("defaults_redefined_class", Twice().m())
    # The subject: each call leaves its default out.
    built = Built(10)
    print("defaults_macro_methods", Built.scaled(), built.plus())
    twin = BuiltTwin(10)
    print("defaults_twin_methods", BuiltTwin.scaled(), twin.plus())
