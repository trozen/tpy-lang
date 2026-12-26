from typing import Protocol
from tpy import Ptr, dynamic, int32

maybe = 3
if maybe > 5:
    del maybe


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


@dynamic
class Meter[T](Protocol):
    def tick(self) -> T: ...
