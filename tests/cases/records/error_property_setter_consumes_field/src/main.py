# A setter with `self: Own[Self]` cannot take a field, as a consuming method
# cannot.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Consuming Methods.)
from typing import Self
from tpy import int32, Own


class H:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self: Own[Self], v: int32) -> None:
        pass


class W:
    h: H

    def __init__(self) -> None:
        self.h = H()


def main() -> None:
    w = W()
    w.h.p = 1  # tpyc: error(/Cannot call consuming method 'p' on a field/)


main()
