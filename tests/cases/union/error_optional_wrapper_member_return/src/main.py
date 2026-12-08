# Returning a member value as `Expr | None` would dangle: a fresh single-value
# return into a wrapper needs `Own[...]` (docs/LANGUAGE_FEATURES.md).
from fixtures import Expr


def give() -> Expr | None:
    return 0  # tpyc: error(/Cannot return local or temporary as 'Expr \| None'/)


def main() -> None:
    print(give() is None)


main()
