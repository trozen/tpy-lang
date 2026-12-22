# A match capture read after the match is declared ahead of it, so the
# subject moves into it: refused for @nomove (LANGUAGE_FEATURES "Movability").
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def f() -> None:
    match P(7):
        case P() as m:  # tpyc: error(/cannot move a P into 'm' here: P is not movable .marked @nomove./)
            pass
    print(m.n)


f()
