# A @nomove value type rebound to a new value moves it into the local's
# storage: refused, naming the rebind (LANGUAGE_FEATURES "Movability").
from tpy import int32, ValueType, nomove


@nomove
class P(ValueType):
    def __init__(self, x: int32 = 0) -> None:
        self.x = x


def f(flag: bool) -> int32:
    p = P(2)
    if flag:
        p = P(1)  # tpyc: error(/cannot move a P into 'p' here: P is not movable .marked @nomove./)
    return p.x


def main() -> None:
    print(f(True))


main()
