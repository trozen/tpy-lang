# A name imported from a module and declared Final later in the importer: a
# read before the declaration reads the import, which a later argument of
# the same call rebinds, so the read is taken before that argument runs.
from typing import Final
from tpy import Own, int8, int32
from defs import N, v, bump


def first[T](x: Own[T], y: Own[int32]) -> Own[T]:
    return x


# The import's value at the read (7), not the value `bump()` leaves (9).
print("import-final", first(v, bump().n))  # tpyc: ok
v: Final[int32] = 4
print("import-final-after", v)

# An imported name declared Final again: a default written after the
# declaration reads this module's Final, and so does a Final built from it.
N: Final[int32] = 10
M: Final[int32] = N


def shadow(x: int32 = N, y: int8 = M) -> int32:  # tpyc: ok
    return x * 100 + y


print("import-shadow", shadow(), shadow(N, M))  # tpyc: ok


def main() -> None:
    # The Final, read after its declaration.
    print("import-final-main", first(v, bump().n))  # tpyc: ok
