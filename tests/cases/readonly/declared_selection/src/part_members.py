# Selection by declaration at a method's overload set, and for a member a
# provider inherits: an undeclared one is no match.
from tpy import dispatch, int32, readonly
from fixtures import Reader, Tagged
from provider import Gauge, Sealed


class Picker:
    @dispatch
    def pick(self, x: Tagged, n: float) -> int32:
        return 2

    @dispatch
    def pick(self, x: Reader, n: int32) -> int32:
        return 1


class Base:
    # Writes nothing, but not declared readonly.
    def read(self) -> int32:
        return 3


class Sub(Base):
    def tag(self) -> int32:
        return 4


class SealedBase:
    @readonly
    def read(self) -> int32:
        return 3


class SealedSub(SealedBase):
    pass


@dispatch
def select(x: Tagged, n: float) -> int32:
    return 2


@dispatch
def select(x: Reader, n: int32) -> int32:
    return 1


def main() -> None:
    p = Picker()
    # A method's set: Gauge.read is undeclared, Tagged runs.
    print("members method", p.pick(Gauge(3), 3))  # tpyc: ok
    print("members method declared", p.pick(Sealed(3), 3))  # tpyc: ok
    # Sub inherits Base's undeclared read: Tagged runs.
    print("members inherited", select(Sub(), 3))  # tpyc: ok
    print("members inherited declared", select(SealedSub(), 3))  # tpyc: ok
