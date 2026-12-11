# A class-body field `int64` hides the imported constructor from a later
# default in that body, so `int64(5)` there names no fixed-int class and the
# default is refused as no constant -- the import says nothing about the
# default (LANGUAGE_FEATURES "`_` wildcard type arguments").
from __future__ import annotations

from tpy import int32, int64


class F:
    int64: int32 = 1
    x: _ = int64(5)  # tpyc: error(/Default field value must be a constant expression.*the class body binds 'int64' to a field before the default/)

    def __init__(self) -> None:
        pass


print(F().x)
