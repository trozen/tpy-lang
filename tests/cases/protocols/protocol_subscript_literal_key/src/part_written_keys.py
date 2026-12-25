# A key whose number is written in it, through a sign, a walrus or a select,
# at a narrow protocol key; the key at an Optional and at a float32; the
# positions beside a function's statement; a typed key.
from typing import Iterator, Protocol
from tpy import dispatch, float32, int8, int32


class ByInt8(Protocol):
    def __getitem__(self, k: int8) -> str: ...


class ByOptInt8(Protocol):
    def __getitem__(self, k: int8 | None) -> str: ...


class ByFloat32(Protocol):
    def __getitem__(self, k: float32) -> str: ...


class Int8OrInt32:
    @dispatch
    def __getitem__(self, k: int8) -> str:
        return "int8 " + str(k)

    @dispatch
    def __getitem__(self, k: int32) -> str:
        return "int32 " + str(k)


class OptInt8OrInt32:
    @dispatch
    def __getitem__(self, k: int8 | None) -> str:
        return "int8 | None " + str(k)

    @dispatch
    def __getitem__(self, k: int32) -> str:
        return "int32 " + str(k)


class Float32OrFloat:
    # The key alone: CPython's stub runs the `float` variant for a literal.
    @dispatch
    def __getitem__(self, k: float32) -> str:
        return str(k)

    @dispatch
    def __getitem__(self, k: float) -> str:
        return str(k)


def written(x: ByInt8, c: bool) -> None:
    # C++ prefers the `int32` parameter for each of them bare.
    print("select:", x[3 if c else 4], x[3 or 3])
    s = x[-(v := 3)]
    print("sign over walrus:", s, v)
    print("sign over select:", x[-(3 if c else 3)])


def optional_key(x: ByOptInt8) -> None:
    # C++ prefers the `int32` parameter for a bare `3`.
    print("optional:", x[3], x[-3])


def float32_key(x: ByFloat32) -> None:
    # C++ prefers the `double` parameter for a bare `0.5`.
    print("float32:", x[0.5], x[-0.5])


def typed_key(x: ByInt8, p: int8) -> None:
    # A key of the protocol's type reaches the class at it, not as an int32.
    print("typed:", x[p])


class Holder:
    first: str

    def __init__(self, x: ByInt8) -> None:
        # a constructor
        self.first = x[5]

    def second(self, x: ByInt8) -> str:
        # a method
        return x[6]


def each(x: ByInt8) -> Iterator[str]:
    # a generator
    yield x[7]


def main() -> None:
    written(Int8OrInt32(), True)
    optional_key(OptInt8OrInt32())
    float32_key(Float32OrFloat())
    typed_key(Int8OrInt32(), 3)
    h = Holder(Int8OrInt32())
    print("constructor:", h.first)
    print("method:", h.second(Int8OrInt32()))
    for s in each(Int8OrInt32()):
        print("generator:", s)
