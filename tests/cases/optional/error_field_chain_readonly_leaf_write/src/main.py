# A field chain narrowed by asserts keeps its receiver's readonly, so a write
# through it is refused (docs/READONLY_DESIGN.md "Core rules": no field writes).
from tpy import int32, readonly


class Inner:
    def __init__(self, v: int32) -> None:
        self.v = v


class Mid:
    q: Inner | None

    def __init__(self, v: int32) -> None:
        self.q = Inner(v)


class Holder:
    o: Mid | None

    def __init__(self, v: int32) -> None:
        self.o = Mid(v)


def f(h: readonly[Holder]) -> None:
    assert h.o is not None
    assert h.o.q is not None
    h.o.q.v = 5  # tpyc: error(/Cannot mutate readonly reference/)


def main() -> None:
    f(Holder(1))


main()
