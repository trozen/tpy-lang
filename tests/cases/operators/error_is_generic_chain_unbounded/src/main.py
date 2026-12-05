# `is` on a `U: T` chain ending at an unbounded `T` is refused, naming `T` as
# the parameter to bound (stricter by design: docs/LANGUAGE_FEATURES.md,
# Operators / Comparison).
def same[T, U: T](a: U, b: U) -> bool:
    return a is b  # tpyc: error(/'U' is bounded by 'T', which has no bound, so it may be a value type, which has no identity; bound 'T' \('T: ReferenceType'\)/)


def main() -> None:
    xs = [1]
    print(same(xs, xs))


main()
