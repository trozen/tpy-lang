# The classes and owned-Optional producers every section shares.
from typing import Optional

from tpy import Own, int32, nocopy, readonly


class Inner:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class A:
    n: int32
    inn: Inner

    def __init__(self, n: int32) -> None:
        self.n = n
        self.inn = Inner(n)

    def bump(self) -> None:
        self.n += 100


class Kid(A):
    z: int32

    def __init__(self, n: int32) -> None:
        super().__init__(n)
        self.z = n + 1


@nocopy
class Token:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box2[T]:
    v: T
    k: int32

    def __init__(self, v: Own[T], k: int32) -> None:
        self.v = v
        self.k = k


def find(n: int32) -> Own[A] | None:
    if n > 0:
        return A(n)
    return None


def find_optional(n: int32) -> Optional[Own[A]]:
    if n > 0:
        return A(n)
    return None


def find_readonly(n: int32) -> Own[readonly[A]] | None:
    if n > 0:
        return A(n)
    return None


def find_kid(n: int32) -> Own[Kid] | None:
    if n > 0:
        return Kid(n)
    return None


def find_token(n: int32) -> Own[Token] | None:
    if n > 0:
        return Token(n)
    return None


def find_box(k: int32) -> Own[Box2[int32]] | None:
    if k > 0:
        return Box2(7, k)
    return None
