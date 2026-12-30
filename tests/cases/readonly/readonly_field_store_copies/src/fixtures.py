# The classes the parts of this case share.
from tpy import int32


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    b: Box

    def __init__(self, n: int32) -> None:
        self.b = Box(n)
