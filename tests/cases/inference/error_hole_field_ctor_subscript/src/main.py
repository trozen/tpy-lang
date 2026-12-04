# A fixed-int constructor fills a field's `_` only as a plain call; a
# subscripted callee is not one, so the type must be written.
from typing import Optional

from tpy import int32, int64


class C:
    v: Optional[_] = int64[int32](4)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
