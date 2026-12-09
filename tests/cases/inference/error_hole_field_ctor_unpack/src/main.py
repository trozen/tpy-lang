# A fixed-int constructor fills a field's `_` only as a plain call of one
# int literal; `**` unpacking is not one, so the type must be written.
from typing import Optional

from tpy import Own, int32, int64


def options() -> Own[dict[str, int32]]:
    return {}


class C:
    v: Optional[_] = int64(4, **options())  # tpyc: error(/field 'v' takes its type from its default; write the type/)

    def __init__(self) -> None:
        pass


print(C().v)
