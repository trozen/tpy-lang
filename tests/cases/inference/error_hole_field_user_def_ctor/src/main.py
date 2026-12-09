# The module's own `def int64`, after the import and before the class, is
# what `int64(5)` calls there: a function call is no constant default.
from tpy import int32, int64


def int64(x: int32) -> int32:
    return x


class C:
    v: _ = int64(5)  # tpyc: error(/Default field value must be a constant expression/)

    def __init__(self) -> None:
        pass


print(C().v)
