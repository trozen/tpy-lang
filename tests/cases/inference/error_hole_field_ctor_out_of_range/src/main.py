# A fixed-int constructor of an out-of-range literal types a field's `_`
# as its class, and its literal is refused at that class's range.
from tpy import uint8


class C:
    w: _ = uint8(256)  # tpyc: error(/Integer literal 256 is outside uint8 range/)

    def __init__(self) -> None:
        pass


print(C().w)
