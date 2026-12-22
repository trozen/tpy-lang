# An `or` whose right operand builds a new @nomove value moves whichever
# operand it selects into the local's storage: refused, though the left one
# names an existing value (LANGUAGE_FEATURES "Movability").
from tpy import int32, ValueType, nomove


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n != 0


def f(a: V) -> int32:
    p = V(1)
    p = a or V(4)  # tpyc: error(/cannot move a V into 'p' here: V is not movable .marked @nomove./)
    return p.n


def main() -> None:
    print(f(V(0)))


main()
