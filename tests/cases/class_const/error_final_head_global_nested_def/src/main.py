# A nested `def` in a function declaring the name `global` rebinds the
# module's name when the function runs: a constant's head it may rebind is
# refused (CPython calls the nested def here).
from typing import Final
from builtins import float as conv


def replace() -> None:
    global conv

    def conv(x: float) -> float:
        return x + 99.0


replace()
K: Final = conv(3.75)  # tpyc: error(/'conv' may be rebound before this constant by function 'replace' through 'global'/)
print(K)
