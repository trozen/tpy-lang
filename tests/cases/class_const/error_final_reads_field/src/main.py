# A class body's field binds its name for the rest of the body: a class
# Final reading it reads the field, not the module's Final K.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar" (initializer reads).
from typing import Final

from tpy import int32

K: Final = 1


class F:
    K: int32 = 8
    N: Final = K + 1  # tpyc: error(/'K' is not a Final constant/)


print(F.N)
