# A readonly list at a library protocol method's mutable parameter
# (`MutableSequence.__setitem__`) is refused naming the caller's lever.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import MutableSequence, Sized
from tpy import int32, readonly


def store(seq: MutableSequence[Sized], x: readonly[list[int32]]) -> None:
    seq.__setitem__(0, x)  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable Sized in argument 'value' -- '__setitem__' is a library function; pass a mutable value$/)


def main() -> None:
    rows: list[Sized] = [[1]]
    store(rows, [2, 3])
    print(len(rows[0]))


main()
