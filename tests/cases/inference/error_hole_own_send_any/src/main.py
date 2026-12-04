# `Own[Send[_]]` filled with `Any` is refused as the spelled
# `Own[Send[Any]]` is: the marker over `Any` leaves `Own[Any]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any

from tpy import Own, Send


def main() -> None:
    a: Any = 1
    x: Own[Send[_]] = a  # tpyc: error(/Own\[Any\] is redundant -- Any is already owning/)
    print(x)


main()
