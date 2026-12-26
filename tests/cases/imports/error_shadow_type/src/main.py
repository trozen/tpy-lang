# A type name a star import binds, shadowed by a local `def`: the annotation
# names the function.
from tpy import *


def int32() -> int:
    return 0


def foo(x: int32) -> int32:  # tpyc: error(/'int32' is a module function here, not a type/)
    return x
