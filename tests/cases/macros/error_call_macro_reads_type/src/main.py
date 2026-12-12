# A call macro sees its arguments' syntax only: reading an argument's type
# is a located error pointing at the typed choice, a resolver macro
# (docs/MACRO_DESIGN.md "Resolver macros").
from tpy import int32
from tmac import tname


def main() -> None:
    n: int32 = 4
    print(tname(n))  # tpyc: error(/macro 'tname' reads an argument's type: call macros see syntax only; choose by type in a @resolver_macro/)


main()
