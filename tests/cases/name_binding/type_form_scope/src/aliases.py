from tpy import int32

type str = int32
type bytes = bool
type Count = int32


class Circle:
    r: int32

    def __init__(self, r: int32) -> None:
        self.r = r
