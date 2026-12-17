# A default `N()` of a free function's own INTEGER type parameter is refused
# as a TYPE parameter's `T()` is: CPython runs it at the def, where `N` is no
# call's type argument.
from tpy import int32


def f[N: int](x: int32 = N()) -> int32:  # tpyc: error(/A parameter default cannot construct the call's type argument `N`; CPython evaluates `N\(\)` when it defines the function/)
    return x


def main() -> None:
    print(f[3]())


main()
