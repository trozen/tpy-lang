# A generic slot's default is judged as its value and checked at each
# instantiation; a protocol method's default is judged at its type.
from typing import Protocol
from tpy import int32, int64


def gen[T](a: T, x: T = 5) -> T:  # tpyc: ok
    return x


class Steps(Protocol):
    def step(self, by: int64 = -int64(2)) -> int64: ...


class Stepper:
    def step(self, by: int64 = -int64(2)) -> int64:
        return by


def through(s: Steps) -> int64:
    return s.step()


class Box[T]:
    # 200 lands in an int32 instantiation.
    x: T = 200

    def __init__(self) -> None:
        pass


def main() -> None:
    print("generic", gen(int64(1)), gen(int32(2)), through(Stepper()),
          Box[int32]().x)
