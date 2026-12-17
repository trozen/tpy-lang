# A class whose `__copy__` says when it runs.
from tpy import Own, int32


class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["C"]:
        return C(self.v + 100)
