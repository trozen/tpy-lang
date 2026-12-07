# Two walruses of one name in sibling arguments are refused: which store wins
# is not fixed (docs/LANGUAGE_FEATURES.md "Walrus order").
from tpy import int32


def two(a: int32, b: int32) -> int32:
    return a * 10 + b


def main() -> None:
    # Both arguments assign `t`.
    print(two((t := 1), (t := 2)))  # tpyc: error(/'t' is assigned with ':=' and assigned again in the same statement/)
    print(t)


main()
