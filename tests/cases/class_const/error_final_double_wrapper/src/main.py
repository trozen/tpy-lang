# `Final` wraps the constant's type once: a second `Final` inside is the
# declared type, which no constant supports.
from typing import Final

from tpy import int32

X: Final[Final[int32]] = 10  # tpyc: error(/Final\[Final\[int32\]\] is not supported/)
print(X)
