# A frame kept open across loop passes beside a binding call at a protocol
# parameter is refused: the loop-frame check reads the binding's signature,
# not the argument's own `peek` (here `@readonly`), so the call may write
# what `g` borrows (BUGS.md#frame-check-twin-refused-binding-accepted).
# The TPy twin (`twin_peek(xs)` with a body calling `p.peek()`) is refused
# alike; an error case holds one error, so the twin is noted, not pinned.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import int32, readonly
from tpy.extern import native


class Peeks(Protocol):
    def peek(self) -> int32: ...


class ReadRows(list[int32]):
    @readonly
    def peek(self) -> int32:
        return len(self)


@native("peek_twice")
def bind_peek(p: Peeks) -> int32: ...


def read_items(xs: ReadRows) -> Iterator[int32]:
    for x in xs:
        yield x


def outer_bind(xs: ReadRows) -> Iterator[int32]:
    for i in range(2):
        g = read_items(xs)  # tpyc: error(/cannot keep 'g' open across passes of this loop: the loop calls 'bind_peek', which may write 'xs'/)
        yield next(g, 0)
        yield bind_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)


def main() -> None:
    rs = ReadRows()
    rs.append(5)
    print(list(outer_bind(rs)))


main()
