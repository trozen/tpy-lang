# A fixed-int constructor with a keyword argument gives a field's `_` no
# type: the type must be written.
from tpy import int64


class C:
    v: _ = int64(a=3)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
