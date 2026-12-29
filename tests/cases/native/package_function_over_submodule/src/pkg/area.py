from tpy import int32


class Shape:
    w: int32

    def __init__(self, w: int32) -> None:
        self.w = w


def area(s: Shape) -> int32:
    return s.w * s.w
