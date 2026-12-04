# A class-body field `tpy` hides the imported module from a later default in
# that body, so `tpy.int64(5)` there names no fixed-int class and the type
# must be written, as for a bare callee the body hides.
from __future__ import annotations

import tpy
from tpy import int32


class F:
    tpy: int32 = 7
    x: _ = tpy.int64(5)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(F().x)
