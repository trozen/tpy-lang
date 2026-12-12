# A constant initializer takes no caller reference (a class attribute would
# shadow the module binding CPython's fallback reads).
from typing import Final

from tpy import int32
from bm import sink_ref

sink: Final[int32] = 3
K: Final[int32] = sink_ref()  # tpyc: error(/macro 'sink_ref': ctx.caller_ref\('sink'\) in a constant initializer or class body is not supported; pass the value as an argument/)
print(K)
