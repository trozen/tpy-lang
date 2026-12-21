# A type name a star import binds, shadowed by a local `def`: the annotation
# names the function. The message still says the import is missing
# (BUGS.md#star-type-name-shadowed-message).
from tpy import *


def int32() -> int:
    return 0


def foo(x: int32) -> int32:  # tpyc: error(/'int32' requires: from tpy import int32/)
    return x
