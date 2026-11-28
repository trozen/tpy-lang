# No variant matches, and declaring Gauge.read readonly would not make one
# match (the Reader variant refuses the int32 too): the refusal notes the
# plain member as a fact and offers no remedy.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import dispatch, int32, readonly
from provider import Gauge


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


@dispatch
def select(x: Reader, n: str) -> int32:
    return 1


@dispatch
def select(x: str, n: int32) -> int32:
    return 2


def main() -> None:
    print(select(Gauge(1), int32(3)))  # tpyc: error(/^No matching overload for 'select' with argument types \(Gauge, int32\): 'Gauge' fills the @readonly 'read' of 'Reader' with a plain method$/)


main()
