# The records the sections of the dict.get(key, default) case share.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Q(P):
    pass


class K:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, o: "K") -> bool:
        return self.n == o.n


class W:
    n: int32
    pad: list[int32]

    def __init__(self, n: int32) -> None:
        self.n = n
        self.pad = [n, n, n, n]
