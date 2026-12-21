# A constant's call-macro head (star-imported) rebound by a `type` alias
# before it is refused: CPython calls the alias there.
from typing import Final

from relay import *

type echo = int
K: Final[int] = echo(2)  # tpyc: error(/'echo' is bound by the type alias on line 7 before this constant/)
print(K)
