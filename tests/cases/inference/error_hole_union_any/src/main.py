# `_ | None` filled with `Any` is refused in its own spelling, as the
# spelled `Any | None` is.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any


def f(x: Any) -> None:
    y: _ | None = x  # tpyc: error(/Any \| None is redundant/)
    print(y)


f(2)
