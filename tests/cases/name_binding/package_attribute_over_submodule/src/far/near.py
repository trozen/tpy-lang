from typing import Final
from tpy import int32

print("must not load")


class C:
    K: Final[int32] = 1

    class D:
        J: Final[int32] = 2


def who() -> str:
    return "submodule"
