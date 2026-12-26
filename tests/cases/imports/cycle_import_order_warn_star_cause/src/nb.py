# `nb` holds both of other's names above the star import: each use reads
# other's binding, as under CPython, so nothing warns.
from other import E, F
from na import *  # tpyc: ok


def main() -> None:
    print("held:", E().v, F().w)
