# A protocol method's `self: _` has no value to deduce it from.
from typing import Protocol


class P(Protocol):
    def m(self: _) -> None: ...  # tpyc: error(/'_' needs a value to deduce its type from, and a parameter has none/)


def main() -> None:
    print("unreachable")


main()
