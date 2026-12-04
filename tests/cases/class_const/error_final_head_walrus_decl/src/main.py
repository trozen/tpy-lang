# A walrus in a declaration's initializer binds its target at module level:
# a constant reading that name after it reads the walrus's value (CPython
# calls 7), so it is refused.
from typing import Final

y = (float := 7)
X: Final = float(2)  # tpyc: error(/'float' is bound by the assignment on line 6 before this constant/)
print(X)
