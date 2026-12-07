# isinstance(s, float) on a protocol only float32 meets folds to False:
# TPy's float32 and float are distinct scalars, no subclass.
from typing import Protocol

from tpy import float32


class AddsF32(Protocol):
    def __add__(self, other: float32) -> float32: ...


# Only float32 conforms to AddsF32, and a class deriving float fails to
# build (BUGS.md#class-derives-scalar-builtin): folds.
def f32_only(s: AddsF32) -> str:
    if isinstance(s, float):  # tpyc: ok
        return "float"
    return "other"


def main() -> None:
    print("f32_only:", f32_only(float32(1.5)))


main()
