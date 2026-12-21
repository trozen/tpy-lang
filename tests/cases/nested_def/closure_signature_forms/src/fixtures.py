# The records several sections share.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Other:
    def __init__(self, n: int32) -> None:
        self.n = n
