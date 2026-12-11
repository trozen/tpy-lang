# The declarations every re-export in this case reaches.
from tpy import int32, int64


class Circle:
    def __init__(self, r: int32) -> None:
        self.r = r


class Rect:
    def __init__(self, w: int32) -> None:
        self.w = w


type Shape = Circle | Rect
type Tree = int32 | list[Tree]
type GTree[T] = T | list[GTree[T]]
type Row[T] = list[T]
type Wide = float
type Count = int64
