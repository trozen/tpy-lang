# The refusal names why the receiver is readonly from the enclosing method's
# recorded cause: `self` of a method of a frozen dataclass.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from dataclasses import dataclass
from tpy import Own, int32


class Box:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Holder:
    b: Box

    def __init__(self, b: Own[Box]) -> None:
        self.b = b

    def get(self) -> int32:
        return self.b.v


@dataclass(frozen=True)
class FrozenWrap:
    h: Holder

    def peek(self) -> int32:
        return self.h.get()  # tpyc: error(/'Holder.get' is not declared readonly -- .*; 'self' is readonly because 'peek' is readonly in a frozen class$/)


print(FrozenWrap(Holder(Box(3))).peek())
