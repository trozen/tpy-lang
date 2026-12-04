# Record types no module here names a union of: each part module declares
# its own alias over them.
from tpy import int32


class Square:
    side: int32

    def __init__(self, side: int32) -> None:
        self.side = side


class Tri:
    base: int32

    def __init__(self, base: int32) -> None:
        self.base = base
