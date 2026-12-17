# A default `T()` of a free function's own type parameter is refused: CPython
# runs it at the def, where `T` is no call's type argument.
from tpy import int32


def pick[T](x: T, y: T = T()) -> T:  # tpyc: error(/A parameter default cannot construct the call's type argument `T`; CPython evaluates `T\(\)` when it defines the function/)
    return y


def main() -> None:
    print(pick(3))


main()
