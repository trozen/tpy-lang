# A `P | None` local of a @nomove value type built from a `P` holds it
# inline, so the P moves in: refused (LANGUAGE_FEATURES "Movability").
from tpy import int32, ValueType, nomove


@nomove
class P(ValueType):
    def __init__(self, x: int32 = 0) -> None:
        self.x = x


def f() -> None:
    p: P | None = P(5)  # tpyc: error(/cannot move a P into 'p' here: P is not movable .marked @nomove./)
    if p is not None:
        print(p.x)


f()
