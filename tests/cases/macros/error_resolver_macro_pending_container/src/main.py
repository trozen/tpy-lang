# A resolver reads an empty list local as filled so far; once the list
# settles wider the selection would change, which is refused, the list
# shown as the list it settled to (docs/MACRO_DESIGN.md "Resolver macros").
from tpy import int32, int64
from rq import q_list


def sum32(xs: list[int64]) -> int32:
    return 100


def sum64(xs: list[int64]) -> int32:
    return 200


def main() -> None:
    xs = []
    xs.append(1)
    print(q_list(xs))  # tpyc: error(/'q_list\(\)' chose sum32 for 'xs' as list\[int32\], but 'xs' is list\[int64\]; annotate its first binding: xs: list\[int64\] = \.\.\./)
    xs.append(int64(2))


main()
