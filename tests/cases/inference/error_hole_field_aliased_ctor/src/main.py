# A fixed-int constructor imported under another name is not spelled as
# its class, so it gives a field's `_` no type: the type must be written.
from tpy import int64 as i64


class C:
    v: _ = i64(5)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
