# A call of a callable whose result is `T | None`, at `T = None`: the
# callable's `None | None` is not None, so `f() is None` would be False
# (BUGS.md#runtime-value-type-disagrees). A callable never called compiles.
from typing import Callable


def is_empty[T](x: T, f: Callable[[], T | None]) -> bool:
    return f() is None


def ignore[T](x: T, f: Callable[[], T | None]) -> int:
    return 7


def main() -> None:
    print(ignore(None, lambda: None))
    print(is_empty(None, lambda: None))  # the call `f()` reads `T | None`  # tpyc: error(/'is_empty' does not yet support `T = None` for its `T \| None` parameter 'f' result/)


main()
