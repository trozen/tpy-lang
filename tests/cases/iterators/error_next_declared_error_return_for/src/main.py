# A `__next__` declaring an error return other than StopIteration is not
# the iterator step, so a `for` over its class is refused.
from tpy import int32, error_return, ReturnException


class Done(Exception, ReturnException):
    pass


class Steps:
    n: int32
    limit: int32

    def __init__(self, limit: int32) -> None:
        self.n = 0
        self.limit = limit

    def __iter__(self) -> "Steps":
        return self

    # The warning is wrong: BUGS.md#next-declared-error-return-stop-warning
    @error_return(Done)
    def __next__(self) -> int32:  # tpyc: warning(/no 'raise StopIteration'/)
        if self.n >= self.limit:
            raise Done()
        self.n += 1
        return self.n


def main() -> None:
    for v in Steps(2):  # tpyc: error(/Cannot iterate over type Steps/)
        print(v)


main()
