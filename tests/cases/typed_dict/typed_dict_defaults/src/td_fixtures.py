# A TypedDict with a field default, constructed from another module.
from typing import TypedDict
from tpy import int32


class Limits(TypedDict):
    lo: int32
    hi: int32 = 10  # tpyc: warning(/default value.*ignored/)
