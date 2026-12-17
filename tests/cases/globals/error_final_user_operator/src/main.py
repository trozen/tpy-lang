# A constant over a user class's operator dunder is refused as a user call is
# (LANGUAGE_FEATURES.md "Final Constants").
from typing import Final
from tpy import int32


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __add__(self, o: "Box") -> int32:
        return self.v + o.v


X: Final = Box(1) + Box(2)  # tpyc: error(/Final variable 'X' requires a compile-time constant/)
print(X)
