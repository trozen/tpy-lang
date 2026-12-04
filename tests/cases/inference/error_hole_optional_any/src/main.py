# `Optional[_]` filled with `Any` is refused as the spelled `Optional[Any]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any, Optional


def main() -> None:
    a: Any = 1
    b: Optional[_] = a  # tpyc: error(/Optional\[Any\] is redundant -- Any already accepts None/)
    print(b)


main()
