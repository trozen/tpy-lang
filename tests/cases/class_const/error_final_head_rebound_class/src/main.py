# A class constant's call-macro head rebound by an assignment before the
# class is refused: CPython calls the int 7 there.
from typing import Final

from echo_macro import echo

echo = 7


class C:
    K: Final[int] = echo(4)  # tpyc: error(/'echo' is bound by the assignment on line 7 before this constant/)


print(C.K)
