# An imported tuple Final at a parameter (and its keyword fill) and at a
# field, as the explicit argument and `self.t = PAIR` read it.
from tpy import int32
from tuple_mod import PAIR, NAMES


def take(x: tuple[int32, int32] = PAIR, y: int32 = 0) -> int32:  # tpyc: ok
    return x[0] * 10 + x[1] + y


class Holder:
    t: tuple[int32, int32] = PAIR  # tpyc: ok
    # A str-element tuple at a field, as `self.n = NAMES` stores it.
    n: tuple[str, int32] = NAMES  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    h = Holder()
    print("tuple", take(), take(y=1), "twin", take(PAIR), h.t, h.n)
