# A class body's method binds its name for the rest of the body: a class
# Final reading it reads the method, no constant.
from typing import Final

from tpy import int32

m: Final = 1


class F:
    def m(self) -> int32:
        return 2

    N: Final = m + 1  # tpyc: error(/'m' is not a Final constant/)


print(F.N)
