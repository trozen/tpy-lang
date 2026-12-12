# A call macro expanding to an @error_return call with another in its
# arguments is refused exactly as the written-out `count(count(10))`
# (BUGS.md#error-return-nested-arg-refused).
from tpy import ReturnException, error_return, int32
from stmt_macros import invoke


class Neg(Exception, ReturnException):
    pass


@error_return(Neg)
def count(n: int32) -> int32:
    if n < 0:
        raise Neg()
    return n


def main() -> None:
    try:
        invoke("count", count(10))  # tpyc: error(/error_return.nested_call/)
    except Neg:
        print("neg")


main()
