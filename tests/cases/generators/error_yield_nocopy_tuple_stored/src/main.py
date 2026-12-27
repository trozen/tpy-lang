# A yielded tuple points at the caller's object: storing it would copy one
# that cannot be copied.
from typing import Iterator
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def each(n: N) -> Iterator[tuple[N, int32]]:
    yield (n, 1)


def main() -> None:
    n = N(1)
    ts: list[tuple[N, int32]] = []
    for t in each(n):
        ts.append(t)  # tpyc: error(/cannot copy non-copyable type 'N' into owned storage/)
    print(n.k, len(ts))


main()
