# `<=` with a readonly value of an empty str subclass on the left: refused by
# the lowering, though CPython runs the `__le__` the class inherits
# (BUGS.md#builtin-subclass-ordering-refused).
from tpy import readonly


class Name(str):
    pass


def upto(a: readonly[Name], b: str) -> bool:
    return a <= b  # tpyc: error(/not yet supported/)


def main() -> None:
    print(upto(Name("a"), "b"))


main()
