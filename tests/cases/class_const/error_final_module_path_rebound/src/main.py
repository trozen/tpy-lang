# A Final's initializer whose module path's head is an import the module
# assigns before it is refused, a function defined under a dead block after
# the assignment notwithstanding: CPython reads `echo` off the int 7 here.
from typing import Final

import echo_macro

echo_macro = 7
if False:
    def echo_macro() -> int:
        return 3
K: Final[int] = echo_macro.echo(4)  # tpyc: error(/'echo_macro' is bound by the assignment on line 8 before this constant/)
print(K)
