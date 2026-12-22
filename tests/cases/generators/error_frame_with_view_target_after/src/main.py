# A generator's `with` target read after the statement (here also a view into
# its manager) is not supported yet: BUGS.md#frame-with-value-target-read-after.
from typing import Iterator
from tpy import int32, ValueType, Array, Span


class Noisy(ValueType):
    v: int32

    def __init__(self, v: int32 = 0) -> None:
        print("noisy", v)
        self.v = v


class ViewBox(ValueType):
    n: Noisy
    s: Span[int32]

    def __init__(self, n: Noisy, s: Span[int32]) -> None:
        self.n = n
        self.s = s

    def first(self) -> int32:
        return self.s[0] + self.n.v


class Buf:
    xs: Array[int32, 3]

    def __init__(self, v: int32) -> None:
        self.xs = [v, v + 1, v + 2]

    def __enter__(self) -> ViewBox:
        sp: Span[int32] = self.xs
        return ViewBox(Noisy(1), sp)

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        print("exited")


def gen() -> Iterator[int32]:
    with Buf(42) as vb:  # tpyc: error(/not yet supported/)
        pass
    yield 0
    yield vb.first()


for v in gen():
    print("got:", v)
