# `zb` holds `za`'s `@dispatch` g when it starts `zc`, then declares its own:
# a variant in another module is another declaration.
from tpy import dispatch
from za import g
import zc  # noqa: E402


@dispatch
def g(x: str) -> int:  # noqa: F811
    return 2
