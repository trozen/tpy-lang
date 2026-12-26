# A constant's call-macro head (star-imported) rebound by a `type` alias
# before it is refused: CPython calls the alias there.
from typing import Final

from relay import *

type echo = int
K: Final[int] = echo(2)  # tpyc: error(/Type alias 'echo' is not callable/)
print(K)
