# A lambda's result binds a bounded T that Gauge meets only with read
# declared readonly: no variant matches. The lambda is typed per candidate,
# so the refusal (worded from the call's argument types) is the plain one.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import Fn, dispatch, int32, readonly
from provider import Gauge


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


@dispatch
def choose[T: Reader](f: Fn[[int32], T], v: int32) -> int32:
    return 1


@dispatch
def choose[T: Reader](f: Fn[[float], T], v: float) -> int32:
    return 2


def main() -> None:
    g = Gauge(7)
    print(choose(lambda x: g, int32(3)))  # tpyc: error(/No matching overload for 'choose' with argument types \(Any, int32\)$/)


main()
