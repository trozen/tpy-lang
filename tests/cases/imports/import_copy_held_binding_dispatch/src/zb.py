# `zb` holds `za`'s `@dispatch` g (by its star import) when it starts `zc`,
# then declares its own: a variant in another module is another declaration.
from tpy import dispatch
from za import *
import zc  # noqa: E402


@dispatch
def g(x: str) -> int:  # noqa: F811
    return 2
