# A macro turning every `yield` into `return` leaves a plain function
# declared `-> Iterator[int32]`, refused as its hand-written twin is.
from typing import Iterator
from tpy import int32
from ymac import yields_to_returns


@yields_to_returns
def gen() -> Iterator[int32]:  # tpyc: error(/Protocol type 'Iterator' cannot be used as a return type/)
    yield 1


def main() -> None:
    print(list(gen()))


main()
