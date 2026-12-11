# `typing.overload` stubs bind the name to each stub in turn under CPython.
from typing import overload


@overload
def g(x: int) -> int: ...


import ob  # noqa: E402


@overload
def g(x: str) -> int: ...


def g(x: int | str) -> int:  # noqa: F811
    return 1
