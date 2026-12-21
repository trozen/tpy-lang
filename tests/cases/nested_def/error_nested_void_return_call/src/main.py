# Not supported yet (BUGS.md#async-void-return-drops-call): returning the
# call of a `-> None` function, here from a nested def. CPython runs it.
from tpy import int32, error_return, ReturnException


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def check(x: int32) -> None:
    if x < 0:
        raise Bad


@error_return(Bad)
def outer(x: int32) -> None:
    def call(y: int32) -> None:
        try:
            return check(y)  # tpyc: error(/not yet supported.*return\.void_value/)
        except Bad:
            print("in")

    call(x)
    check(x)


def main() -> None:
    try:
        outer(1)
    except Bad:
        print("bad")


main()
