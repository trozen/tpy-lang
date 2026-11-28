# A method's bound on a class type parameter is met by declaration: a plain
# method filling a `@readonly` requirement is refused, naming it.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import int32, readonly


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Gauge:
    def __init__(self) -> None:
        pass

    def read(self) -> int32:
        return 4


class Service[T]:
    def __init__(self) -> None:
        pass

    def check[T: Reader](self) -> int32:
        return 1


def main() -> None:
    s = Service[Gauge]()
    print(s.check())  # tpyc: error(/Method 'check' requires type parameter 'T' to satisfy 'Reader', but 'Gauge' does not conform: 'Gauge' fills the @readonly 'read' of 'Reader' with a plain method -- if it does not write self, declare 'Gauge.read' @readonly/)


main()
