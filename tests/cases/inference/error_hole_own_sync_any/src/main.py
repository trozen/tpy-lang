# `Own[Sync[_]]` filled with `Any` is refused as the spelled
# `Own[Sync[Any]]` is: the marker over `Any` leaves `Own[Any]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any

from tpy import Own, Sync


def main() -> None:
    a: Any = 1
    x: Own[Sync[_]] = a  # tpyc: error(/Own\[Any\] is redundant -- Any is already owning/)
    print(x)


main()
