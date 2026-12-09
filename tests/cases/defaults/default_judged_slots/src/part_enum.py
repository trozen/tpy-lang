# An enum member at an `Any` slot is taken as the explicit argument and
# `self.x = E.B` take it.
from enum import IntEnum
from typing import Any


class E(IntEnum):
    A = 1
    B = 2


def any_param(x: Any = E.A) -> Any:  # tpyc: ok
    return x


class AnyField:
    # Constructed only: an `Any` field read is not lowered yet.
    x: Any = E.B  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    AnyField()
    print("enum-any", any_param(), any_param(E.A))
