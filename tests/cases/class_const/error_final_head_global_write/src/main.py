# A constant's head that a function rebinds through `global` is refused:
# the call may run before the constant (it does here; CPython calls 7).
from typing import Final

from echo_macro import echo


def replace() -> None:
    global echo
    echo = 7


replace()
K: Final[int] = echo(2)  # tpyc: error(/'echo' may be rebound before this constant by function 'replace' through 'global'/)
print(K)
