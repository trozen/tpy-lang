# Value types and helpers the defaults of the other modules build; the
# module `part_cross` fills them from imports none of these names.
from typing import Final
from tpy import ValueType, int32, int64


class Dur(ValueType):
    ms: int64

    def __init__(self, s: int64) -> None:
        self.ms = s * 1000

    # Hashable, so a dataclass field takes it as its default.
    def __eq__(self, other: 'Dur') -> bool:
        return self.ms == other.ms

    def __hash__(self) -> int:
        return hash(self.ms)


def wait(d: Dur = Dur(3), z: Dur = Dur(0), o: Dur | None = Dur(7),
         k: int64 = 5) -> int64:
    # Every default is filled at a call that names `k` alone.
    return d.ms + z.ms + (o.ms if o is not None else 0) + k


# A constant `part_reads` imports by name, and `main` reads through this
# module.
BASE: Final[int32] = 2
