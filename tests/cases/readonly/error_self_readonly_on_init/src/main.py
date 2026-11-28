# `self: readonly[Self]` on `__init__` is refused: a constructor writes its
# receiver.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Self
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self: readonly[Self], n: int32) -> None:  # tpyc: error(/readonly\[Self\] is not allowed on '__init__'/)
        self.n = n


print(Box(1).n)
