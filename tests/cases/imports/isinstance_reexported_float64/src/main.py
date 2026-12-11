# A star-re-exported `float64` (`Wide`) tests as `float64` itself: a
# `float32` is no `float64` to TPy's types, through either spelling
# (BUGS.md#isinstance-fixed-int-not-int).
from tpy import float32, float64
from relay import *


def main() -> None:
    v = float32(1.5)
    print("wide", isinstance(v, Wide), isinstance(v, float64))  # tpyc: ok


main()
