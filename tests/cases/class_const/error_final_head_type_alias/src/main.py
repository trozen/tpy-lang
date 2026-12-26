# A constant's conversion head rebound by a `type` alias before it is refused:
# CPython calls the alias there.
from typing import Final

type float = int
K: Final[int] = float(2)  # tpyc: error(/'float' is bound by the type alias on line 5 before this constant/)
print(K)
