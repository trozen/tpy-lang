# A conditional whose one arm builds a new @nomove value moves whichever arm
# it selects into the local's storage: refused, though the other arm names
# an existing value (LANGUAGE_FEATURES "Movability").
from tpy import int32, ValueType, nomove


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


def f(a: V, c: bool) -> int32:
    p = V(1)
    p = a if c else V(3)  # tpyc: error(/cannot move a V into 'p' here: V is not movable .marked @nomove./)
    return p.n


def main() -> None:
    print(f(V(2), True))


main()
