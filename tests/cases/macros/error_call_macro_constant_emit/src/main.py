# A constant initializer's expansion emits no helper: no later pass would
# register it.
from typing import Final

from tpy import int32
from bm import five

K: Final[int32] = five()  # tpyc: error(/call macro 'five' emits a function in a constant initializer, which no later pass registers/)
print(K)
