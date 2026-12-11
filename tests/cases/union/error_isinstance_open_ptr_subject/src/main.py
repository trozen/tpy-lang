# isinstance() on a `Ptr` to a union with an open type parameter member is
# refused like the union itself: the test reads the pointee
# (BUGS.md#isinstance-typeparam-union-member-folds).
from tpy import Ptr, int64


def check[T](p: Ptr[T | int64]) -> bool:
    return isinstance(p, str)  # tpyc: error(/isinstance\(\) on 'Ptr\[T \| int64\]' is not supported yet/)


print("ok")
