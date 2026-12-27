# An owned object behind a `@dynamic` protocol cannot be copied into `Any`.
from typing import Any, Protocol
from tpy import Own, dynamic, int32


@dynamic
class Dyn(Protocol):
    def go(self) -> int32: ...


class A(Dyn):
    def go(self) -> int32:
        return 1


def store(d: Own[Dyn]) -> None:
    a: Any = d  # tpyc: error(/cannot store move-only type 'Dyn'/)
    print(a is not None)


def main() -> None:
    store(A())


main()
