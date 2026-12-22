# A copy of a @nomove value type bound in both arms of an if moves into
# storage declared ahead of the if: refused (LANGUAGE_FEATURES "Movability").
from tpy import int32, ValueType, nomove, copy


@nomove
class P(ValueType):
    def __init__(self, x: int32 = 0) -> None:
        self.x = x


def f(a: P, c: bool) -> int32:
    if c:
        z = copy(a)
    else:
        z = copy(a)  # tpyc: error(/cannot store a copy of P in 'z' here: P is not movable .marked @nomove./)
    return z.x


def main() -> None:
    print(f(P(1), True))


main()
