# An `except ... as` capture in a function declaring the name `global`
# rebinds the module's name when the function runs: a constant's head it
# may rebind is refused (CPython leaves the name unbound after the handler).
from typing import Final
from builtins import float as conv


def replace() -> None:
    global conv
    try:
        raise ValueError("boom")
    except ValueError as conv:
        pass


replace()
K: Final = conv(3.75)  # tpyc: error(/'conv' may be rebound before this constant by function 'replace' through 'global'/)
print(K)
