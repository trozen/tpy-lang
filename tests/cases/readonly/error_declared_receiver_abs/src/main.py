# abs() of a readonly value runs its `__abs__`, which must be declared
# readonly as for a direct `v.__abs__()`.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Vec:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def __abs__(self) -> int32:
        return -self.x if self.x < 0 else self.x


def measure(v: readonly[Vec]) -> int32:
    return abs(v)  # tpyc: error(/Cannot call non-readonly method '__abs__' on readonly reference: 'Vec.__abs__' is not declared readonly -- if it does not write self, mark it '@readonly'$/)


print(measure(Vec(-5)))
