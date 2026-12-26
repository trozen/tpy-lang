from tpy import int32


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 2

    def v(self) -> int32:
        self.n += 1
        return self.n
