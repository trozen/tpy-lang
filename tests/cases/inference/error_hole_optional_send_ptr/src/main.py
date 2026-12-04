# `Optional[Send[_]]` filled with a pointer asks the marker as the spelled
# `Optional[Send[Ptr[int32]]]` does.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Optional

from tpy import Ptr, Send, int32


def main() -> None:
    p: Ptr[int32] = None
    x: Optional[Send[_]] = p  # tpyc: error(/`Send\[Ptr\[int32\]\]`: 'Ptr\[int32\]' is not Send/)
    print(x is None)


main()
