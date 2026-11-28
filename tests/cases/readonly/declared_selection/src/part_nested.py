# A requirement nested in a member's signature (Holder.get() -> Gauge at
# Provider's get() -> Reader) or in a class-shadowed bound (Service[Gauge]
# has check() only where Gauge meets Reader) is met only by declaration.
from typing import Protocol
from tpy import dispatch, int32
from fixtures import Reader, Tagged
from provider import Gauge, Sealed


class Provider(Protocol):
    def get(self) -> Reader: ...


class Checked(Protocol):
    def check(self) -> int32: ...


class Holder:
    g: Gauge

    def __init__(self) -> None:
        self.g = Gauge(7)

    def get(self) -> Gauge:
        return self.g

    def tag(self) -> int32:
        return 8


class SealedHolder:
    s: Sealed

    def __init__(self) -> None:
        self.s = Sealed(7)

    def get(self) -> Sealed:
        return self.s


class Service[T]:
    def __init__(self) -> None:
        pass

    def check[T: Reader](self) -> int32:
        return 1

    def tag(self) -> int32:
        return 2


@dispatch
def provide(h: Tagged, n: float) -> int32:
    return 2


@dispatch
def provide(h: Provider, n: int32) -> int32:
    return 1


@dispatch
def checked(x: Tagged, n: float) -> int32:
    return 2


@dispatch
def checked(x: Checked, n: int32) -> int32:
    return 1


# The same set in the order its declared case runs it.
@dispatch
def checked_first(x: Checked, n: int32) -> int32:
    return 1


@dispatch
def checked_first(x: Tagged, n: float) -> int32:
    return 2


def main() -> None:
    # The nested Gauge.read is undeclared: Tagged runs.
    print("nested", provide(Holder(), 3))  # tpyc: ok
    print("nested declared", provide(SealedHolder(), 3))  # tpyc: ok
    # The shadowed bound is unmet by declaration: Tagged runs.
    print("shadow", checked(Service[Gauge](), 3))  # tpyc: ok
    # Sealed meets the shadowed bound by declaration: Checked runs.
    print("shadow declared", checked_first(Service[Sealed](), 3))  # tpyc: ok
