# A `@dataclass` hole field whose default calls a function is refused with
# the dataclass remedy, as its written twin `w: int32 = mk()` is, though the
# hole is filled before the class macro applies.
from dataclasses import dataclass

from tpy import int32


def mk() -> int32:
    return 1


@dataclass
class D:
    w: _ = mk()  # tpyc: error(/Default field value must be a constant expression.*; use field\(default_factory=\.\.\.\)/)


print(D().w)
