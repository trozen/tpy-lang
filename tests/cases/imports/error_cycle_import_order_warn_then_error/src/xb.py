# Also imports `rt`, outside the cycle, whose names `xa` relays.
import rt  # noqa: F401
from xa import x  # tpyc: warning(/CPython cannot import.*'x' is only declared \(rt.py:3\)/)


def read() -> int:
    return x
