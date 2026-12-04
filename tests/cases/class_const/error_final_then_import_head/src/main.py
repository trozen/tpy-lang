# An import after a module `Final` rebinds its name: a constant reading it
# then reads the import's value (CPython prints 7), so it is refused.
from typing import Final

X: Final = 3
from lib import X
K: Final = X  # tpyc: error(/'X' is bound by the import of 'lib.X' on line 6 before this constant/)
print(K)
