# A body builder emits a record and a function: module declarations of
# this module, importable by name like written ones.
from tpy import int32
from outmac import MakeExported


def run() -> int32:
    m = MakeExported()
    r = m.finish()
    return r
