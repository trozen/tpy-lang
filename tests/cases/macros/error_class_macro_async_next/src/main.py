# A macro-built `async def __next__` is refused at registration, as the
# source spelling is (iterators/error_async_next).
from tpy import int32
from asyncmac import add_async_next


# The refusal names the class: the built method has no source line.
@add_async_next
class Counter:  # tpyc: error(/async def __next__ is not supported on 'Counter': a `for` calls __next__ without awaiting it/)
    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    print(Counter(0).n)


main()
