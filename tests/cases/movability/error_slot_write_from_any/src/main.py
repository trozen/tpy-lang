# A @nomove value extracted from Any is a value of its own, moved into the
# local's storage: refused (LANGUAGE_FEATURES "Movability").
from typing import Any, cast
from tpy import int32, ValueType, nomove


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


def f(a: Any) -> int32:
    p = V(1)
    p = cast(V, a)  # tpyc: error(/cannot move a V into 'p' here: V is not movable .marked @nomove./)
    return p.n


def main() -> None:
    print(f(V(9)))


main()
