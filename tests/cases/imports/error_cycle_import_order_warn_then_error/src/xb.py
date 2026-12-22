# `rt` is imported only for the C++ build: BUGS.md#cycle-reexported-global-missing-include.
import rt  # noqa: F401
from xa import x  # tpyc: warning(/CPython cannot import.*'x' is only declared \(rt.py:3\)/)


def read() -> int:
    return x
