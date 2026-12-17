# An unannotated alias of a readonly parameter stays readonly after a loop that
# may rebind it to a mutable value (the loop may not run).
from tpy import int32, readonly


class Box:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def set_v(self, v: int32) -> None:
        self.v = v


def observe(p: readonly[Box], flag: bool, q: Box) -> None:
    alias = p
    while flag:
        alias = q
    alias.set_v(99)  # tpyc: error(/Cannot call non-readonly method 'set_v' on readonly reference/)


observe(Box(1), False, Box(2))
