# The from-import of a name `ua` only copies later is warned.
# `uc`, outside the cycle, defines it; importing it here as well
# changes nothing.
import uc  # noqa: F401
from ua import value  # tpyc: warning(/'value' is imported from 'ua' while 'ua' is still being imported -- .* before it binds 'value' \(ua\.py:3\); CPython raises ImportError.*\. Move the import at ua\.py:3 above that import/)


def f() -> int:
    return value
