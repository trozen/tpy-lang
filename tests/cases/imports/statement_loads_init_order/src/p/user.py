# A later import rebinds the name a relative from-list bound to a submodule.
from . import a as ns
import bb as ns  # tpyc: ok -- alias: `ns` is `bb` from here on
from bb import B


def show(x: ns.B) -> int:
    return 3


def main() -> None:
    print("alias:", show(B()))
