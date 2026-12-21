# `int64(5)` calls the module's own `def int64` here, not the star-imported
# fixed-int class: a function call is no field default, so the hole field is
# refused as `v: int32 = int64(5)` is, not asked for a type that refusal
# follows.
from tpy import *


def int64(x: int32) -> int32:
    return x


class C:
    v: _ = int64(5)  # tpyc: error(/Default field value must be a constant expression.*; compute it in '__init__'/)

    def __init__(self) -> None:
        pass


print(C().v)
