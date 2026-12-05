# `x is None` on a `ReferenceType`-bounded `T` is refused, even as a test: a
# sub-protocol of `ReferenceType` admits a nullable `Ptr` or Optional type
# argument (BUGS.md#reference-type-subprotocol-unsound), so until that fact
# lands no protocol bound decides the test (stricter by design:
# docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ReferenceType


class A:
    def __init__(self) -> None:
        pass


def is_none[T: ReferenceType](a: T) -> bool:
    if a is None:  # tpyc: error(/'a' is a 'T', which may be None at some instantiations.*spell its type 'T \| None'/)
        return True
    return False


print(is_none(A()))
