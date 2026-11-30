# A generic `T | None` is no `Ptr[T]` (a value Optional at a value `T`; LANGUAGE_FEATURES
# "`T | None` in generic contexts"): returning one as the other is a type mismatch.
from tpy import Ptr


def as_ptr[T](o: T | None) -> Ptr[T]:
    return o  # tpyc: error(/Type mismatch in return value: expected Ptr\[T\], got T \| None/)


def main() -> None:
    print(as_ptr(3) is None)


main()
