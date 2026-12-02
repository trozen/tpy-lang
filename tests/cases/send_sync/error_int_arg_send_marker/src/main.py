# A `(Send)` marker on a generic is checked at its open extent: Ring[N]
# holds Array[NS, N], which holds NS whatever N is, so it is not Send.
from tpy import Array, Ptr, Send, int32


class NS:
    def __init__(self, p: Ptr[int32]) -> None:
        self.p = p


class Ring[N: int](Send):  # tpyc: error(/declares Send but field 'items: Array\[NS, N\]' is not Send/)
    items: Array[NS, N]
