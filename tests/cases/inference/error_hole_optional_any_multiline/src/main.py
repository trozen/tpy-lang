# A filled annotation's error is reported at the part that gives it, as
# its spelled twin's: the `Optional[...]` line of a multiline tuple.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any, Optional

from tpy import int32


def run(a: Any) -> None:
    x: tuple[
        int32,
        Optional[_],  # tpyc: error(/Optional\[Any\] is redundant -- Any already accepts None/)
    ] = (1, a)
    print(x[0])


run(3)
