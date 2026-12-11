# A default computed at each call reads its names where CPython evaluates
# it, at the def: a class the module binds only after the def raises
# NameError there, so TPy refuses it.
from tpy import ValueType, int64


class A:
    def __init__(self) -> None:
        pass

    def m(self, d: 'Late' = Late(3)) -> int64:  # tpyc: error(/reads 'Late'; 'Late' is bound by the definition only after the def, on line \d+; CPython raises NameError there/)
        return d.n


class Late(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n


def main() -> None:
    print(A().m())


main()
