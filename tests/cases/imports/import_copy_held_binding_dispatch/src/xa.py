# `xa` star-imports itself between `@dispatch` variants: the copy is the
# overload set, which its later variant only extends.
from tpy import dispatch


@dispatch
def f(x: int) -> int:
    return 1


from xa import *  # noqa: E402  # tpyc: ok
import xb  # noqa: E402


@dispatch
def f(x: str) -> int:  # noqa: F811
    return 2
