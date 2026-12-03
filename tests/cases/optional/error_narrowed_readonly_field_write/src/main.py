# A one-hop Optional field narrowed under a readonly receiver stays readonly,
# so a write through it is refused (docs/READONLY_DESIGN.md "Core rules").
from tpy import int32, readonly


class Mid:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    o: Mid | None

    def __init__(self, n: int32) -> None:
        self.o = Mid(n)


def f(h: readonly[Holder]) -> None:
    if h.o is not None:
        h.o.n = 5  # tpyc: error(/Cannot mutate readonly reference/)


def main() -> None:
    f(Holder(1))


main()
