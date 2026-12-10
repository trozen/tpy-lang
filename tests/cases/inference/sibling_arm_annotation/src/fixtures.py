# Records the sibling_arm_annotation parts share.
from tpy import int32, Own


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    o: A | None

    def __init__(self, o: Own[A | None]) -> None:
        self.o = o


def make_holder(n: int32) -> Own[Holder]:
    return Holder(A(n))
