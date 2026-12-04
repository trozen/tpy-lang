# A Final takes its type from its value only at the top level of the
# module: inside a block the type is written.
# Tracked: BUGS.md#block-final-value-dropped.
from typing import Final

if True:
    X: Final = 5  # tpyc: error(/takes its type from its value only at the top level of the module/)
print(X)
