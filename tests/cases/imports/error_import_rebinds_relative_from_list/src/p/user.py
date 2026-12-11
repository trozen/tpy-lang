from . import a as ns
import bb as ns  # tpyc: error(/'import bb as ns' \(line 2\) rebinds 'ns', which line 1 binds to module 'p.a'/)
from bb import B


def show(x: ns.B) -> int:
    return 3


def main() -> None:
    print("alias:", show(B()))
