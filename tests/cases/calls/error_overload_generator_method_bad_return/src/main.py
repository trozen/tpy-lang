# An @overload generator method whose implementation returns other than Iterator[T]
# is refused, as its free-function twin is (LANGUAGE_FEATURES.md "Generator functions").
from typing import Iterator, overload
from tpy import int32


class C:
    def __init__(self) -> None:
        pass

    @overload
    def gen(self, x: int32) -> Iterator[int32]: ...
    @overload
    def gen(self, x: str) -> Iterator[int32]: ...
    def gen(self, x: int32 | str) -> int32:  # tpyc: error(/Generator method must have return type 'Iterator\[T\]', got 'int32'/)
        yield 1


def main() -> None:
    for v in C().gen(1):
        print(v)


main()
