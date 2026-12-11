# A function call is no field default, so a field's `_` it would type is
# refused as the written type's field is, not asked to be written.
from tpy import int32


def foo(x: int32) -> int32:
    return x


class C:
    v: _ = foo(4)  # tpyc: error(/Default field value must be a constant expression.*; compute it in '__init__'/)

    def __init__(self) -> None:
        pass


print(C().v)
