# A fixed-int constructor fills a field's `_` only as a plain call of one
# int literal; `**` unpacking is no constant, so the default is refused.
from typing import Optional

from tpy import Own, int32, int64


def options() -> Own[dict[str, int32]]:
    return {}


class C:
    v: Optional[_] = int64(4, **options())  # tpyc: error(/Default field value must be a constant expression/)

    def __init__(self) -> None:
        pass


print(C().v)
