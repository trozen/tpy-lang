# A fixed-int constructor of an out-of-range literal gives a field's `_`
# no type: the type must be written.
from tpy import uint8


class C:
    w: _ = uint8(256)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().w)
