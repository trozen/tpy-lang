# Past the overload set's later variant, `ya` declares `g` again as a class.
from tpy import dispatch


@dispatch
def g(x: int) -> int:
    return 1


import yb  # noqa: E402


@dispatch
def g(x: str) -> int:  # noqa: F811
    return 2


class g:  # noqa: F811
    pass
