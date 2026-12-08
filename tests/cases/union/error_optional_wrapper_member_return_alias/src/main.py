# An `A` returned as the alias `B` holding it is a member value of `B`: the
# fresh `B` would dangle (docs/LANGUAGE_FEATURES.md, Union/Optional section).
from tpy import int32

type A = int32 | list[A]
type B = A | list[B]


def f(a: A) -> B:
    return a  # tpyc: error(/Cannot return local or temporary as reference/)


def main() -> None:
    x: A = 1
    f(x)


main()
