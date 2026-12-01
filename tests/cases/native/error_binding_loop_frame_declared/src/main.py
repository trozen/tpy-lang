# The deferred loop-frame check reads a binding's signature: a protocol
# parameter not spelled `readonly[...]` may be written, so `g` cannot stay
# open across passes. The declared union does not decide it: with `arg`
# declared `ReadRows` alone the call is refused the same way. The union
# declared inside the loop body is refused alike (one error per case, so
# it is not pinned here).
from typing import Iterator, Protocol
from tpy import int32
from tpy.extern import cpp_template


class Peeks(Protocol):
    def peek(self) -> int32: ...


class ReadRows(list[int32]):
    def peek(self) -> int32:
        return len(self)


class WriteRows(list[int32]):
    def peek(self) -> int32:
        self.append(9)
        return len(self)


@cpp_template("{0}.peek()")
def look(p: Peeks) -> int32: ...


def items(xs: ReadRows) -> Iterator[int32]:
    for x in xs:
        yield x


def outer(xs: ReadRows) -> Iterator[int32]:
    arg: ReadRows | WriteRows = xs
    for i in range(3):
        g = items(xs)  # tpyc: error(/cannot keep 'g' open across passes of this loop: the loop calls 'look', which may write 'arg'/)
        yield next(g, 0)
        if isinstance(arg, ReadRows):
            # the signature's protocol parameter answers, narrowed or not
            look(arg)  # tpyc: warning(/Passing borrowed container 'xs'/)


def main() -> None:
    a = ReadRows()
    a.append(8)
    print(list(outer(a)))


main()
