# A parameter has no value to deduce a `_` from: refused, naming the position.
def total(xs: list[_]) -> int:  # tpyc: error(/'_' needs a value to deduce its type from, and a parameter has none; write the type/)
    return len(xs)


def main() -> None:
    print(total([1, 2]))


main()
