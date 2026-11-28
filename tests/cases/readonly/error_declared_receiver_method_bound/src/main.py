# A generic method's own protocol bound is met only by declaration: a plain
# member filling a `@readonly` requirement misses it, refused as any other
# inferred bound miss.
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


class Service:
    def __init__(self) -> None:
        pass

    def check[T: Reader](self, x: T) -> int32:
        return 1


def main() -> None:
    print(Service().check(Gauge()))  # tpyc: error(/Cannot infer type arguments for method 'check'/)


main()
