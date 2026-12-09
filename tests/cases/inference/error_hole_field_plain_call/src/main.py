# A function call gives a field's `_` no type yet: the type must be
# written.
from tpy import int32


def foo(x: int32) -> int32:
    return x


class C:
    v: _ = foo(4)  # tpyc: error(/field 'v' takes its type from its default; write the type/)

    def __init__(self) -> None:
        pass


print(C().v)
