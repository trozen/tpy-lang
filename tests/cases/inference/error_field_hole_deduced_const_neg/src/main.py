# A field's `_` over a negated class constant whose own type is deduced:
# the constant's type is not known yet, so the field's type must be written.
from __future__ import annotations

from typing import Final


class Gauge:
    K: Final = 7
    level: _ = -K  # tpyc: error(/field 'level' takes its type from its default; write the type/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Gauge().level)


main()
