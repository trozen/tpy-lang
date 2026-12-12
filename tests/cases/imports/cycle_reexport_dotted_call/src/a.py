# Declares `g` and calls it through `b`, which re-exports it.
from tpy import int32


def g() -> int32:
    return 7


import b


def run() -> None:
    print("via b", b.g())  # tpyc: ok
