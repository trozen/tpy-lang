# A `global` writer a function macro adds makes a constant's head
# rebindable: refused as the hand-written writer is
# (class_const/error_final_head_global_write).
from typing import Final
from builtins import float as conv
from globmac import rebind_conv


@rebind_conv
def replace() -> None:
    pass


replace()
K: Final = conv(3.75)  # tpyc: error(/'conv' may be rebound before this constant by function 'replace' through 'global'/)
print(K)
