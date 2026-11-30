# A generator's generic `V | None` local first bound by a walrus from a
# fresh value is refused: the walrus converts into the field's form as the
# frame's statements do, and a fresh value needs storage of the write's own,
# which the frame does not hold (BUGS.md#generic-optional-frame-local-const).
from typing import Iterator
from tpy import Own, copy, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def mk[V](x: V) -> Own[V | None]:
    return copy(x)


def is_none[V](x: V | None) -> bool:
    return x is None


def gen[V](x: V) -> Iterator[bool]:
    yield is_none(m := mk(x))  # the refused frame walrus  # tpyc: error(/res\.local_storage/)
    yield m is None


def main() -> None:
    print(list(gen(P(1))))


main()
