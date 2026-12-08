# A call result lending its member-value argument's wrapper temporary would
# dangle: a fresh single-value return needs `Own[...]` (docs/LANGUAGE_FEATURES.md).
from fixtures import Expr


def ident(x: Expr | None) -> Expr | None:
    return x


def fwd() -> Expr | None:
    return ident(0)  # tpyc: error(/Cannot return local or temporary as 'Expr \| None'/)


def main() -> None:
    print(fwd() is None)


main()
