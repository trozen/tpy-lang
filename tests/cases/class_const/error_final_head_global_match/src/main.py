# A `match` capture in a function declaring the name `global` rebinds the
# module's name when the function runs: a constant's head it may rebind is
# refused (CPython binds the captured 7 there).
from typing import Final
from builtins import float as conv


def replace() -> None:
    global conv
    match 7:
        case conv:
            pass


replace()
K: Final = conv(3.75)  # tpyc: error(/'conv' may be rebound before this constant by function 'replace' through 'global'/)
print(K)
