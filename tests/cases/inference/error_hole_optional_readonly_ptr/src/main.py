# `Optional[readonly[_]]` filled with a pointer is refused as the spelled
# `Optional[readonly[Ptr[int32]]]` is on a local.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Optional

from tpy import Ptr, int32, readonly


def main() -> None:
    p: Ptr[int32] = None
    x: Optional[readonly[_]] = p  # tpyc: error(/readonly\[Ptr\[int32\]\] cannot be used as a variable type/)
    print(x is None)


main()
