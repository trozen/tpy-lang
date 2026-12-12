# A call macro as a class field default is a call, refused as its written
# twin `K: int32 = h(4)` is, with the field's remedy.
from tpy import int32
from em import twice


class C:
    K: int32 = twice(4)  # tpyc: error(/Default field value must be a constant expression .*; compute it in '__init__'/)


print(C.K)
