# A protocol method's generic `T | None` result in a generic body is refused
# (BUGS.md#generic-protocol-optional-result-refused).
from typing import Protocol
from tpy import int32


class Getter[T](Protocol):
    def get(self) -> T | None: ...


class Holder[T]:
    def __init__(self, v: T | None) -> None:
        self._val = v

    def get(self) -> T | None:
        return self._val


def use_proto[T](g: Getter[T]) -> T | None:
    return g.get()  # tpyc: error(/method\.protocol\.ret_type/)


def main() -> None:
    print(use_proto(Holder[int32](3)))


main()
