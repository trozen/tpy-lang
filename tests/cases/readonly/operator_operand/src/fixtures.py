# Vec: an ordinary class with arithmetic operators, shared by the parts.
from __future__ import annotations
from tpy import Own, int32, readonly


class Vec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, k: int32) -> int32:
        return self.n + k

    def __sub__(self, k: int32) -> int32:
        return self.n - k

    def __mul__(self, k: int32) -> Own[Vec]:
        return Vec(self.n * k)

    def __floordiv__(self, k: int32) -> int32:
        return self.n // k

    def __mod__(self, k: int32) -> int32:
        return self.n % k

    def __and__(self, k: int32) -> int32:
        return self.n & k

    def __lshift__(self, k: int32) -> int32:
        return self.n << k

    def __radd__(self, k: int32) -> int32:
        return k * 100 + self.n

    def __rsub__(self, k: int32) -> int32:
        return k - self.n

    def __neg__(self) -> int32:
        return -self.n

    def __pos__(self) -> int32:
        return self.n + 1000

    def __invert__(self) -> int32:
        return ~self.n


def make(n: int32) -> Own[readonly[Vec]]:
    return Vec(n)
