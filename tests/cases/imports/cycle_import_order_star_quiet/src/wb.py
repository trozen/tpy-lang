# value is bound in `wa` when `wb` runs.
# `wc`, outside the cycle, defines it; importing it here as well
# changes nothing.
import wc  # noqa: F401
from wa import value  # tpyc: ok


def f() -> int:
    return value
