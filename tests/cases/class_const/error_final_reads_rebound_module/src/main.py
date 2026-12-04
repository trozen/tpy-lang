# A module name the module rebinds to a variable before a Final's
# initializer reads it is that variable there, no module: CPython raises
# AttributeError. LANGUAGE_FEATURES.md "Final Constants" (initializer reads).
from typing import Final

import math

math = 7
X: Final = math.floor(2.5)  # tpyc: error(/'math' is bound by the assignment on line 8 before this constant/)
print(X)
