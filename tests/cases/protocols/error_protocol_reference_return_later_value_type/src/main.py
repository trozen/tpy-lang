# A requirement returning ReferenceType is not met by a later ValueType class, in either order
# (LANGUAGE_FEATURES.md "@nocopy Types": a ValueType class is no ReferenceType).
from typing import Protocol

from tpy import ReferenceType, ValueType


class P(Protocol):
    def pick(self, v: "V") -> ReferenceType: ...


class Maker(P):  # tpyc: error(/method 'pick' has wrong signature: expected 'def pick\(self, V\) -> ReferenceType', got 'def pick\(self, V\) -> V'/)
    def pick(self, v: "V") -> "V":
        return v


class V(ValueType):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


print(Maker().pick(V(1)).n)
