# The module's own `def int64`, after the import and before the class, is
# what `int64(5)` calls there: no fixed-int constructor, so the type must
# be written.
from tpy import int32, int64


def int64(x: int32) -> int32:
    return x


class C:
    v: _ = int64(5)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
