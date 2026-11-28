# Each implicit dunder a readonly receiver runs, declared readonly; a static
# and a class method through a readonly instance.
from tpy import int32, readonly


class Vec:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    @readonly
    def __abs__(self) -> int32:
        return -self.x if self.x < 0 else self.x


class Adder:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    @readonly
    def __call__(self, n: int32) -> int32:
        return n + self.k


class Guard:
    def __init__(self) -> None:
        pass

    @readonly
    def __enter__(self) -> int32:
        return 5

    @readonly
    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass


class Sized3:
    def __init__(self) -> None:
        pass

    def __len__(self) -> int32:
        return 3


class Tool:
    def __init__(self) -> None:
        pass

    @staticmethod
    def twice(x: int32) -> int32:
        return 2 * x

    @classmethod
    def eight(cls) -> int32:
        return 8


def run(v: readonly[Vec], a: readonly[Adder], g: readonly[Guard],
        s: readonly[Sized3], tool: readonly[Tool]) -> None:
    print("dunders abs", abs(v))  # tpyc: ok
    print("dunders call", a(3), a.__call__(3))  # tpyc: ok
    with g as five:  # tpyc: ok
        print("dunders with", five)
    if s:  # tpyc: ok
        print("dunders truth", len(s))
    print("dunders static", tool.twice(4), tool.eight())  # tpyc: ok


def main() -> None:
    run(Vec(-6), Adder(1), Guard(), Sized3(), Tool())
