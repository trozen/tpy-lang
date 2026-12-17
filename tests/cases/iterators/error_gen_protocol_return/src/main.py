# A generator declaring a protocol return other than `Iterator[T]` is refused once its body
# is known to yield; CPython runs it (BUGS.md#generator-iterable-return-refused).
from typing import Iterable
from tpy import int32


class C:
    def items(self) -> Iterable[int32]:  # tpyc: error(/Generator method must have return type 'Iterator\[T\]', got 'Iterable\[int32\]'/)
        yield 1


def main() -> None:
    print(list(C().items()))


main()
