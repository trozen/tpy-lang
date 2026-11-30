# A callable returning `T | None` escapes a generic at `T = int32 | None`
# into a concrete body, where `T | None` is no Optional of `T`: its call
# there is refused at once (BUGS.md#runtime-value-type-disagrees).
from typing import Callable
from tpy import int32


def make[T](x: T) -> Callable[[], T | None]:
    return lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)


def main() -> None:
    x: int32 | None = None
    print(make(x)() is None)  # a callee that is no name  # tpyc: error(/calling the result of 'make\(\.\.\.\)' is not supported yet: its `T \| None` result has `T = int32 \| None`/)


main()
