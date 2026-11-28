# A readonly argument at a mutable protocol parameter is refused as such once
# Gauge.read is declared readonly and the Reader variant matches: declaring
# the member does not make the call valid.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import dispatch, int32, readonly


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...


class Gauge:
    @readonly
    def read(self) -> int32:
        return 7

    def tag(self) -> int32:
        return 8


@dispatch
def select(x: Reader, n: int32) -> int32:
    return 1


@dispatch
def select(x: readonly[Tagged], n: float) -> int32:
    return 2


def run(x: readonly[Gauge]) -> None:
    print(select(x, int32(3)))  # tpyc: error(/Cannot pass readonly\[Gauge\] as mutable Reader in argument 'x' -- declare the parameter 'readonly\[Reader\]'/)


run(Gauge())
