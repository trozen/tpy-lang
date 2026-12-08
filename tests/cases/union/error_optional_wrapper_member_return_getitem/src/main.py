# A `__getitem__` result lending its member-value key's wrapper temporary would
# dangle, as a call's does: needs `Own[...]` (LANGUAGE_FEATURES.md, Union/Optional).
from fixtures import Expr


class K:
    def __getitem__(self, o: Expr | None) -> Expr | None:
        return o


def fwd(k: K) -> Expr | None:
    return k[0]  # tpyc: error(/Cannot return local or temporary as 'Expr \| None'/)


def main() -> None:
    print(fwd(K()) is None)


main()
