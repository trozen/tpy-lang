# `Own[_]` filled with `Any` is refused as the spelled `Own[Any]` is.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any, Callable

from tpy import Own


def f(x: Any) -> None:
    cb: Callable[[], Own[_]] = lambda: x  # tpyc: error(/Own\[Any\] is redundant/)
    print(cb())


f(2)
