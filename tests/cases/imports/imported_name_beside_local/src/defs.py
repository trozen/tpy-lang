# The types the importers bind under their own names, each also the short
# name of a different local type there.
from tpy import int32, int64

type Wide = int64
type Text = str
type Count = int64
type Total = int64
type Duo[T] = tuple[T, int64]


class Point:
    def __init__(self, x: int32) -> None:
        self.x = x
