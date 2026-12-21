# User-defined function named 'copy' should NOT trigger unnecessary copy warning,
# even when a star import of tpy also binds copy (user def shadows the import)
from tpy import *


class Box:
    value: int32


def copy(b: Own[Box]) -> Own[Box]:
    return b


def consume(b: Own[Box]) -> int32:
    return b.value


def main():
    b = Box()
    b.value = 42
    print(consume(copy(b)))  # tpyc: ok


main()
