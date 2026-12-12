# A constant initializer's expansion binds no generated name: it expands
# after the module's generated names are spelled.
from typing import Final

from tpy import int32
from bm import fresh_comp

K: Final[int32] = fresh_comp()  # tpyc: error(/call macro 'fresh_comp' binds the fresh name 'x' in a constant initializer, where no generated name can be spelled/)
print(K)
