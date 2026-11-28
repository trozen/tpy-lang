# A library member the user cannot declare: BytesIO.getvalue is not declared
# readonly, so the Fallback variant runs; a local provider declaring it runs
# the HasGetValue variant. A readonly argument takes the readonly variant.
import io
from typing import Protocol
from tpy import dispatch, int32, readonly
from fixtures import Reader, Tagged
from provider import Gauge


class HasGetValue(Protocol):
    @readonly
    def getvalue(self) -> bytes: ...


class Fallback(Protocol):
    @readonly
    def tell(self) -> int32: ...


class Buffer:
    @readonly
    def getvalue(self) -> bytes:
        return b"hi"


@dispatch
def pick(x: Fallback, n: float) -> int32:
    return 2


@dispatch
def pick(x: HasGetValue, n: int32) -> int32:
    return 1


@dispatch
def select(x: readonly[Tagged], n: float) -> int32:
    return 2


@dispatch
def select(x: Reader, n: int32) -> int32:
    return 1


def run(x: readonly[Gauge]) -> None:
    # Reader is no match (Gauge.read undeclared): readonly[Tagged] runs.
    print("readonly arg", select(x, 3))  # tpyc: ok


def main() -> None:
    print("library", pick(io.BytesIO(b"hi"), 1))  # tpyc: ok
    print("library declared", pick(Buffer(), 1))  # tpyc: ok
    run(Gauge(3))
