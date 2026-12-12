# A record whose field hides a local class keeps an imported union alias
# field spelled by the alias: its expansion would name `int32_t`, which
# another field hides.
from tpy import int32
from aliases import Num


class Other:
    pass


class Holder:
    Other: bool
    int32_t: bool
    n: Num  # tpyc: ok -- spelled `Num`, as on master

    def __init__(self) -> None:
        self.Other = True
        self.int32_t = False
        self.n = 1


def main() -> None:
    h = Holder()
    print("alias field in shadowing record:", h.n, h.Other, h.int32_t)
