# A readonly value is refused at a plain protocol parameter, all of whose
# methods are readonly: the parameter must say readonly[...].
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Sized
from tpy import int32, readonly


def get_len(s: Sized) -> int32:
    return len(s)


def observe(items: readonly[list[int32]]) -> None:
    print(get_len(items))  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable Sized in argument 's' -- declare the parameter 'readonly\[Sized\]'/)


observe([1, 2])
