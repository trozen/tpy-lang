# A generic rebind from an @error_return call moves the checked result into
# the bound name: refused at the @nomove instantiation, and the escape asks
# for a call without @error_return, as the concrete twin's does.
from tpy import int32, Own, nomove, error_return, ReturnException


class E(Exception, ReturnException):
    pass


@nomove
class P:
    def __init__(self, x: int32 = 0) -> None:
        self.x = x


class Wrap[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x


class Factory[T]:
    @error_return(E)
    def make(self, x: Own[T]) -> Own[Wrap[T]]:
        return Wrap[T](x)


@error_return(E)
def f[T](fac: Factory[T], x: Own[T], y: Own[T]) -> int32:
    e = Wrap[T](x)
    e = fac.make(y)  # tpyc: error(/cannot move a Wrap.P. into .e. here: at .f.P.. .called at main.py:37./)
    return 2


def main() -> None:
    try:
        print(f(Factory[P](), P(1), P(2)))
    except E:
        print(0)


main()
