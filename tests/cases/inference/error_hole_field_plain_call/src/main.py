# A function call gives a field's `_` no type yet: the type must be
# written.
from tpy import int32


def foo(x: int32) -> int32:
    return x


class C:
    v: _ = foo(4)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
