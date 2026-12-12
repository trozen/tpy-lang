# A resolver reads a pending number at the width it has so far and its
# selection is checked again once the number settles: a later store that
# changes the pick is refused, asking for the annotation
# (docs/MACRO_DESIGN.md "Resolver macros").
from tpy import int32
from rq import q_w


def w_int32(x: int32) -> str:
    return "int32"


def w_int(x: int) -> str:
    return "int"


def big() -> int:
    return 2 ** 40


def main() -> None:
    k = 0
    print(q_w(k))  # tpyc: error(/'q_w\(\)' chose w_int32 for 'k' as int32, but 'k' is int; annotate its first binding/)
    k = big()


main()
