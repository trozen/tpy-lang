# A walrus target read by an earlier call argument is refused: argument order is
# not fixed (docs/LANGUAGE_FEATURES.md "Walrus order").
from tpy import int32


def two(a: int32, b: int32) -> int32:
    return a * 10 + b


def main() -> None:
    t = 1
    # The first argument reads `t`, the second assigns it.
    print(two(t, (t := 5)))  # tpyc: error(/'t' is assigned with ':=' and used in the same statement, where TPy does not fix the order of evaluation; put the assignment and the use in separate statements/)
    print(t)


main()
