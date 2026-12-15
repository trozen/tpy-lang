# A default_factory naming `Array`, imported only as `Arr`, names nothing
# in this module (CPython: NameError); it never falls back to the builtin.
from dataclasses import dataclass, field

from tpy import Array as Arr, int32


@dataclass
class Bag:
    a: Arr[int32, 3] = field(default_factory=Array)  # tpyc: error(/'Array' requires: from tpy import Array/)


def main() -> None:
    print(len(Bag().a))


main()
