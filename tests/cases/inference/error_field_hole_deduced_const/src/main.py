# A field whose type comes from a class constant whose own type is deduced.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from __future__ import annotations

from typing import Final


class Limits:
    TOP: Final = 10


class Gauge:
    level: _ = Limits.TOP  # tpyc: error(/field 'level' takes its type from its default 'Limits.TOP', a class constant whose type is deduced from its value too/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Gauge().level)


main()
