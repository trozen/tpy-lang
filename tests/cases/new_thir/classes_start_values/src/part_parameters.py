# The defaults of parameters are the constants that those of fields may be: written out or
# named. (`int64(5)` is one, too, on the real library only: `tests/cases/defaults`.)
from typing import Final
from tpy import *
from limits import LIMIT, NAME


class Sized:
    STEP: Final[int32] = 4
    size: int32 = STEP
    name: str = ""

    # Constructor.
    def __init__(self, more: int32 = STEP, wide: int64 = 5, share: float = 3) -> None:
        self.size += more
        self.wide = wide
        self.share = share

    def up(self, by: int32 = -STEP, name: str = NAME) -> int32:
        # Method.
        self.size += by
        self.name = name
        return self.size

    # Special methods, which nobody gives the last argument.
    def __len__(self, more: int32 = STEP) -> int32:
        return self.size - more

    def __getitem__(self, k: int32, more: int32 = LIMIT) -> int32:
        return self.size + k + more


def add(a: int32, b: int32 = LIMIT, c: int32 = 7, raw: bytes = b"a\0") -> int32:
    if raw != b"a\0":
        return 0
    return a + b * c


def main() -> None:
    s = Sized()
    print("sized", s.size)
    print("sized", s.wide)
    print("sized", s.share / 2)
    print("up", s.up())
    print("up", s.name)
    print("up", s.up(1, "given"))
    print("up", s.name)
    print("len", bool(s))
    print("element", s[1])
    print("add", add(1))
    print("add", add(1, 2))
    print("add", add(1, raw=b"a"))
    t = Sized(1, share=0.5)
    print("sized", t.size + s.size)
    print("sized", t.share)
