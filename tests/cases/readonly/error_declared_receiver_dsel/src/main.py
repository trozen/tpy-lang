# No variant matches by declaration: "No matching overload" notes that
# Gauge.read fills Reader's @readonly 'read' as a plain method, a fact only --
# it does not predict that declaring it makes a variant match.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import dispatch, int32, readonly
from provider import Gauge


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Sized(Protocol):
    def size(self) -> int32: ...


@dispatch
def select(x: Reader, v: int32) -> int32:
    return 1


@dispatch
def select(x: Sized, v: float) -> int32:
    return 2


def run(g: Gauge) -> None:
    print(select(g, 3))  # tpyc: error(/No matching overload for 'select' with argument types \(Gauge, int\): 'Gauge' fills the @readonly 'read' of 'Reader' with a plain method$/)


run(Gauge(3))
