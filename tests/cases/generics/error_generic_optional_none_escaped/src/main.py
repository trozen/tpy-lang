# A callable returning `T | None` escapes a generic at `T = None` into a
# concrete body: its call there is refused at once
# (BUGS.md#runtime-value-type-disagrees).
from typing import Callable


def make[T](x: T) -> Callable[[], T | None]:
    return lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)


def main() -> None:
    g = make(None)
    print(g() is None)  # the escaped callable's `None | None` result  # tpyc: error(/calling 'g' is not supported yet: its `T \| None` result has `T = None`/)


main()
