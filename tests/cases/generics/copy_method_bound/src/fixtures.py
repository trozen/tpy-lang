# The object that cannot be copied.
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def dup(self) -> int32:
        return self.k
