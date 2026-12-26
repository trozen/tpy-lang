# `qa` starts `qb` before it defines E and F.
import qb


class E:
    v: int

    def __init__(self) -> None:
        self.v = 4


class F:
    w: int

    def __init__(self) -> None:
        self.w = 5
