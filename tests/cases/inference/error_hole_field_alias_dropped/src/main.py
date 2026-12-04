# A field whose `_` an alias drops takes only the defaults a `_` would:
# the restriction follows the annotation as written.
from tpy import int32

type First[A, B] = A


class C:
    v: First[int32, _] = -(-5)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
