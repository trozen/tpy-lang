# A lambda captures an optional `@dynamic` parameter: it holds the pointer,
# so the object behind it is not copied.
from typing import Callable, Protocol
from tpy import dynamic, int32


@dynamic
class Dyn(Protocol):
    def go(self) -> int32: ...


class A(Dyn):
    def go(self) -> int32:
        return 4


def run(f: Callable[[], int32]) -> int32:
    return f()


def opt(d: Dyn | None) -> int32:
    return run(lambda: 3 if d is None else 4)  # tpyc: ok


def main() -> None:
    print(opt(A()), opt(None))


main()
