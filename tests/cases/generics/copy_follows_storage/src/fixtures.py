# What the parts share: an object that cannot be copied, a generic class that
# only points at its `T`, and the same class written out.
from __future__ import annotations
from tpy import Ptr, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Points[T]:
    p: Ptr[T]
    k: int32

    def __init__(self, p: Ptr[T], k: int32) -> None:
        self.p = p
        self.k = k

    def __call__(self) -> int32:
        return self.k


class PointsN:
    p: Ptr[N]
    k: int32

    def __init__(self, p: Ptr[N], k: int32) -> None:
        self.p = p
        self.k = k

    def __call__(self) -> int32:
        return self.k
