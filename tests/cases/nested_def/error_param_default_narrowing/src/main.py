# A nested def's Final default at a narrower slot is refused where the slot
# does not hold its value, as a module def's is.
from typing import Final
from tpy import int8, int32

K: Final[int32] = 200


def outer() -> None:
    def inner(x: int8 = K) -> None:  # tpyc: error(/Default parameter value must be a constant expression/)
        print(x)
    inner(4)


outer()
