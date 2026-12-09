# float() of an int past every float raises OverflowError in CPython at the
# def, so it folds to no constant: refused as a default (a float literal
# past the range, `1e400`, is infinity).
def f(x: float = float(2 ** 1100)) -> float:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
