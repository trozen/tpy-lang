# A protocol with two @readonly requirements both filled by plain methods: the
# no-match note names every such member, not only the first.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import dispatch, int32, readonly


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...

    @readonly
    def unit(self) -> int32: ...


class Gauge:
    def __init__(self) -> None:
        pass

    def unit(self) -> int32:
        return 4

    def read(self) -> int32:
        return 3


@dispatch
def pick(x: Reader, n: int32) -> int32:
    return 1


@dispatch
def pick(x: str, n: float) -> int32:
    return 2


def run(g: Gauge) -> None:
    print(pick(g, 3))  # tpyc: error(/'Gauge' fills the @readonly 'read' of 'Reader' with a plain method; 'Gauge' fills the @readonly 'unit' of 'Reader' with a plain method$/)


run(Gauge())
