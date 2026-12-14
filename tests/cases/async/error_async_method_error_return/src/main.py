# An async method with a written @error_return is refused, worded as the
# declared decorator (an async `__next__` without one: iterators/error_async_next).
from tpy import error_return, ReturnException, int32


class Err(Exception, ReturnException):
    pass


class Fetcher:
    def __init__(self) -> None:
        self.n = 0

    @error_return(Err)
    async def fetch(self) -> int32:  # tpyc: error(/async def \+ @error_return is not yet supported on async method 'fetch' of 'Fetcher'/)
        return self.n


def main() -> None:
    print(Fetcher().n)


main()
