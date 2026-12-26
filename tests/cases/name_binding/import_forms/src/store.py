from tpy import int32

__all__ = ["N"]
N = 1
V = 5
count = 3


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n
