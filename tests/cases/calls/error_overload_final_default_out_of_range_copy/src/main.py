# A `Final` default out of an omitting copy's int8 range: that copy declares
# no default, so the omitting call matches no copy.
from typing import Final, overload
from tpy import int8, int32

K: Final[int32] = 200


@overload
def k(x: int8) -> str: ...
@overload
def k(x: int32, y: str) -> str: ...
def k(x: int8 | int32 = K, y: str = "") -> str:
    return str(x) + y


def main() -> None:
    print(k())  # tpyc: error(/No matching overload for 'k' with argument types \(\)/)


main()
