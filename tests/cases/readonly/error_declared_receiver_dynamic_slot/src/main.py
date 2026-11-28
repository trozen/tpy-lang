# An undecorated override of a @readonly @dynamic slot is refused, though it
# writes nothing.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import dynamic, int32, readonly


@dynamic
class Lens(Protocol):
    @readonly
    def focus(self) -> int32: ...


class Convex(Lens):
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    @readonly
    def focus(self) -> int32:
        return self.k


class Concave(Convex):
    def focus(self) -> int32:  # tpyc: error(/'Concave.focus' is not declared readonly, but it fills the @readonly 'focus'/)
        return -self.k


print(Concave(2).focus())
