# An `except E as x` capture that shadows a parameter named `x` is refused
# as the exception variable it is, not as the parameter, when rebound.
from tpy import int32, error_return, ReturnException


class Err(Exception, ReturnException):
    n: int32

    def __init__(self, n: int32) -> None:
        super().__init__()
        self.n = n


@error_return(Err)
def fail(n: int32) -> None:
    raise Err(n)


def match_capture(x: Err, other: Err) -> None:
    try:
        fail(3)
    except Err as x:
        match other:
            case x:  # tpyc: error(/Cannot reassign exception variable 'x' of type 'Err'/)
                print("arm", x.n)
        print("after", x.n)


def main() -> None:
    match_capture(Err(1), Err(7))


main()
