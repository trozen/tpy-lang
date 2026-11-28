# `self: readonly[Self]` on an override of a plain @dynamic slot is refused
# as `@readonly` is: the slot's virtual is non-const.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol, Self
from tpy import dynamic, int32, readonly


@dynamic
class Counter(Protocol):
    def get(self) -> int32: ...


class Impl(Counter):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def get(self: readonly[Self]) -> int32:  # tpyc: error(/'Impl.get' takes a readonly receiver, but the 'get' it fills in @dynamic protocol 'Counter' is not readonly -- drop 'readonly\[Self\]' from self/)
        return self.v


print(Impl(1).get())
