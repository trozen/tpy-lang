# `builtins` holds only what CPython's does.
from builtins import TextIO  # tpyc: error(/'TextIO' not found in module 'builtins'/)


def f(x: TextIO) -> None:
    x.write("x")
