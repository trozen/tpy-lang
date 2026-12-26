# A class naming itself in its own body is read before any of its bindings: the
# assignment below is what is wrong, not that read.
from tpy import int32


class list:
    def __init__(self, v: int32) -> None:
        self.v = v

    def dup(self) -> "list":
        return list(self.v)  # tpyc: error(/'list' is not callable/)


list = 1
