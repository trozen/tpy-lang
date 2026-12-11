# A default computed at each call past a protocol method's parameters is
# refused (LANGUAGE_FEATURES "Default parameter and field values").
from typing import Protocol
from tpy import ValueType


class Flag(ValueType):
    on: bool

    def __init__(self, on: bool) -> None:
        self.on = on


class P(Protocol):
    def m(self) -> bool: ...


class C:
    def __init__(self) -> None:
        pass

    def m(self, x: Flag = Flag(True)) -> bool:  # tpyc: error(/which is not allowed on a method code uses through protocol 'P'/)
        return x.on


def f(p: P) -> bool:
    return p.m()


def main() -> None:
    print(f(C()))


main()
