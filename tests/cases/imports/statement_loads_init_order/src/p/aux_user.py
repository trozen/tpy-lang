# A promoted relative from-list qualifies a type.
from .auxpkg import leaf
from bb import B


def show(x: B, y: leaf.L) -> int:  # tpyc: ok -- aux: `leaf` qualifies a type
    return 3 + y.v


def main() -> None:
    print("aux:", show(B(), leaf.L()))
