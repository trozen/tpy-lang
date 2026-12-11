# A class-body field `tpy` hides the imported module from a later default in
# that body, so `tpy.int64(5)` there names no fixed-int class: the default is
# refused as no constant, as for a bare callee the body hides.
from __future__ import annotations

import tpy
from tpy import int32


class F:
    tpy: int32 = 7
    x: _ = tpy.int64(5)  # tpyc: error(/Default field value must be a constant expression.*the class body binds 'tpy' to a field before the default/)

    def __init__(self) -> None:
        pass


print(F().x)
