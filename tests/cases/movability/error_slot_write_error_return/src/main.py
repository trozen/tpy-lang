# An @error_return call's checked result moves into the local after
# the error check: refused for @nomove (BUGS.md#error-return-bind-in-place).
from tpy import int32, Own, nomove, error_return, ReturnException


class E(Exception, ReturnException):
    pass


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@error_return(E)
def emake(n: int32) -> Own[P]:
    if n < 0:
        raise E()
    return P(n)


@error_return(E)
def use(n: int32) -> int32:
    e = emake(n)  # tpyc: error(/cannot move a P into 'e' here: P is not movable .marked @nomove./)
    return e.n


def main() -> None:
    try:
        print(use(4))
    except E:
        print("error")


main()
