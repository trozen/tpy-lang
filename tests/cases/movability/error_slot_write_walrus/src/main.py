# A walrus target is declared ahead of the statement holding it, so its value
# moves there: refused for @nomove (LANGUAGE_FEATURES "Movability").
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(c: bool) -> None:
    if c and (w := P(5)).n > 0:  # tpyc: error(/cannot move a P into 'w' here: P is not movable .marked @nomove./)
        print(w.n)


f(True)
