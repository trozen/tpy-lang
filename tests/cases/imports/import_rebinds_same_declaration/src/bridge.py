from tpy import int32


class C:
    def __init__(self) -> None:
        pass

    def v(self) -> int32:
        return 1


# q imports C back from this module: the same class, not a rebinding.
from q import *  # tpyc: ok
from q import C  # tpyc: ok
