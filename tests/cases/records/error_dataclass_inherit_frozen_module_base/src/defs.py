from dataclasses import dataclass
from tpy import int32


@dataclass(frozen=True)
class Rec:
    a: int32 = 1
