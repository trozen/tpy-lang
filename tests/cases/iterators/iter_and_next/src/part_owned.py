# A comprehension over an `__iter__` that hands its elements over: each one is
# the loop's own, moved into the result.
from typing import Iterator
from tpy import int32, nocopy, Own


@nocopy
class Token:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Source:
    def __iter__(self) -> Iterator[Own[Token]]:
        yield Token(3)
        yield Token(4)


def main() -> None:
    s = Source()
    print("owned values", [t.v for t in s])
    kept = [t for t in s]  # tpyc: ok
    kept[0].v += 10
    print("owned kept", [t.v for t in kept], [t.v for t in s if t.v > 3])
