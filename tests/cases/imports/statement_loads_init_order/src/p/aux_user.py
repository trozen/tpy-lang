# A promoted relative from-list before them leaves `ns` to the later import.
from .auxpkg import leaf
from . import a as ns
import bb as ns  # tpyc: ok -- aux: `ns` is `bb` from here on
from bb import B


def show(x: ns.B, y: leaf.L) -> int:  # tpyc: ok -- aux: `leaf` qualifies a type
    return 3 + y.v


def main() -> None:
    print("aux:", show(B(), leaf.L()))
