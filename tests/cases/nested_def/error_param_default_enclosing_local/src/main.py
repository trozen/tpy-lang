# A nested def's default reads the enclosing function's parameter, which
# shadows the module Final: no constant, refused as any local is.
from typing import Final
from tpy import int32

K: Final[int32] = 7


def outer(K: int32) -> None:
    def inner(x: int32 = K) -> None:  # tpyc: error(/Default parameter value 'K' must be a module-level Final constant/)
        print(x)
    inner(4)


outer(3)
