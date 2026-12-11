# A protocol method's default stays a constant (LANGUAGE_FEATURES
# "Default parameter and field values").
from typing import Protocol
from tpy import ValueType, int64


class Dur(ValueType):
    ms: int64

    def __init__(self, ms: int64) -> None:
        self.ms = ms


class Waits(Protocol):
    def wait(self, d: Dur = Dur(5)) -> int64: ...  # tpyc: error(/a protocol method's default is a constant/)


def main() -> None:
    print(1)


main()
