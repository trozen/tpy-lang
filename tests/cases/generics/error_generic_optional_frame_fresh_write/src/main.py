# A generator's generic `V | None` local written from a value the plain body
# holds in storage of the write's own is refused: the frame has no such
# storage for it, as master's generic frame local has none.
from typing import Iterator
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def gen_lent[V](d: dict[str, V], k: str, dflt: V) -> Iterator[bool]:
    m: V | None = None
    yield True
    m = d.get(k, dflt)  # the refused frame write  # tpyc: error(/res\.local_storage/)
    yield m is None


def main() -> None:
    print(list(gen_lent({"a": P(4)}, "a", P(2))))


main()
