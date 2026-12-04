# A class the module names `_` keeps its meaning in an annotation, beside a
# bare `Final` taking its type from the value.
from typing import Final

LEVEL: Final = 3  # tpyc: type(int32)


class _:
    n: int

    def __init__(self) -> None:
        self.n = LEVEL


def main() -> None:
    x: _ = _()  # tpyc: type(_)
    x.n += 1
    print("underscore:", x.n, LEVEL)
