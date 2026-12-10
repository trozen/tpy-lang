# A lambda returning a member value at a recursive alias `| None` borrow
# result builds a new wrapper the returned pointer would point at; the
# def twin's return is refused the same way.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from tpy import Fn

type Expr = int | list[Expr]


def run(f: Fn[[int], Expr | None], k: int) -> None:
    r = f(k)
    print(r is None)


def main() -> None:
    # The subject: `0` is an `int` member, not an existing `Expr`.
    run(lambda k: 0, 3)  # tpyc: error(/Cannot return a member value as 'Expr \| None' from this lambda.*Own\[Expr \| None\]/)


main()
