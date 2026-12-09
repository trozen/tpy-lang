# A binding's Final default is judged at its slot as a bodied def's is: a
# float Final at an `int32 | str` slot is refused.
from typing import Final
from tpy import int32
from tpy.extern import cpp_template

K: Final[float] = 1.5


@cpp_template("({0})")
def f(x: int32 | str = K) -> int32: ...  # tpyc: error(/expected int32 \| str, got float/)


def main() -> None:
    print(1)


main()
