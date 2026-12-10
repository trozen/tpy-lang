# A @dynamic base whose subclass lives in another module than the frame
# that holds it, and a generic subclass.
from typing import Protocol
from tpy import int32, dynamic, Own


@dynamic
class Talker(Protocol):
    def speak(self) -> int32: ...


class Base(Talker):
    def __init__(self, n: int32) -> None:
        self.n = n

    def speak(self) -> int32:
        return self.n


class Sub(Base):
    def __init__(self, n: int32, extra: int32) -> None:
        super().__init__(n)
        self.extra = extra

    def speak(self) -> int32:
        return self.n + self.extra


class GenSub[T](Base):
    def __init__(self, n: int32) -> None:
        super().__init__(n)

    def echo(self, v: T) -> T:
        return v

    def speak(self) -> int32:
        return self.n + 1


def make_sub(n: int32) -> Own[Sub]:
    return Sub(n, 100)


def make_gen_sub(n: int32) -> Own[GenSub[int32]]:
    return GenSub[int32](n)
