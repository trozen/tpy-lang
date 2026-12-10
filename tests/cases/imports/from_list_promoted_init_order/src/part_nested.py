# A package a from-list loads keeps its submodules loadable, and a later
# star import keeps that from-list's submodule load.
from pkg import e  # tpyc: ok -- nested: pkg.e loads here
from pkg import *  # tpyc: ok
from pkg.e import leaf  # tpyc: ok -- nested: the promoted pkg.e's child loads


def main() -> None:
    print("nested:", e.N, leaf.N)
