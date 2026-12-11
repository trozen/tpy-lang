# A @native class's method cannot take a default computed at each call:
# its C++ declaration is the binding's.
from tpy import ValueType, int32
from tpy.extern import native


class Tag(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


@native("::BoundBox")
class Bound(ValueType):
    val: int32

    def __init__(self, x: int32 = 3) -> None: ...

    def __len__(self, x: Tag = Tag(5)) -> int32: ...  # tpyc: error(/Parameter 'x' of 'Bound.__len__' has a default computed at each call, which a method of a @native class cannot have \(the bound code supplies its own defaults\); give 'x' a constant default/)


def main() -> None:
    print(len(Bound()))


main()
