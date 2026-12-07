# A later comparator reassigning the middle operand, which its link reads again,
# is refused (docs/LANGUAGE_FEATURES.md "Walrus order").
def main() -> None:
    t = 3
    # `t` is the middle operand; the last comparator assigns it.
    print(0 < t < (t := 5))  # tpyc: error(/'t' is assigned with ':=' and used in the same statement, where TPy does not fix the order of evaluation; put the assignment and the use in separate statements/)


main()
