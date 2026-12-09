# A field's `_` over a non-Final ClassVar read through its class is refused
# as the spelled field is.
from __future__ import annotations
from typing import ClassVar
from tpy import int32


class B:
    K: ClassVar[int32] = 4


class C:
    k: _ = B.K  # tpyc: error(/'B.K' is a class variable/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(C().k)


main()
