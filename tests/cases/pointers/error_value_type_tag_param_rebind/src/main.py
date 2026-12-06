# A `ValueType` record whose type argument is a reference type counts as
# holding it, so its parameter's rebind is refused as a reference parameter's
# is, although its fields hold no reference
# (BUGS.md#value-type-record-type-arg-counts-as-reference; the `Tag[int32]`
# twin rebinds).
from tpy import ValueType, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Tag[T](ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def tag_param(v: Tag[P]) -> int32:
    v = Tag[P](2)  # tpyc: error(/Cannot reassign parameter 'v' of type 'Tag\[P\]'; assign to a new local variable instead/)
    return v.n


def main() -> None:
    print(tag_param(Tag[P](1)))


main()
