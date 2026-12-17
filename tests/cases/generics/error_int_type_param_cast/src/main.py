# `cast(N, x)` with an integer type parameter: a cast target must be a type,
# and an integer type parameter is a value, so the cast is refused.
# Documented: docs/LANGUAGE_FEATURES.md "Type parameters bind their names".
from typing import Any, cast
from tpy import int32


class Box[N: int]:
    def get(self, x: Any) -> int32:
        cast(N, x)  # tpyc: error(/'N' is an integer type parameter here, not a type/)
        return 42


def main() -> None:
    print(Box[3]().get(6))


main()
