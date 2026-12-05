# `is` on two `Ptr[T]` operands of an unbounded `T` is refused: the pointee
# may be a value type, which has no identity (stricter by design:
# docs/LANGUAGE_FEATURES.md, Operators / Comparison; the unbounded-`T` gap is
# BUGS.md#identity-generic-param-rejects).
from tpy import Ptr, take_ptr


class A:
    def __init__(self) -> None:
        pass


def same[T](p: Ptr[T], q: Ptr[T]) -> bool:
    return p is q  # tpyc: error(/'T' has no bound, so it may be a value type.*bound it \('T: ReferenceType'\)/)


def main() -> None:
    a = A()
    p = take_ptr(a)
    print(same(p, p))


main()
