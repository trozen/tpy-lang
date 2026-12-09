# Dataclass defaults: one judgment serves the field initializer, the
# synthesized `__init__` and every keyword-filled construction.
from dataclasses import dataclass, field
from typing import Final
from tpy import int32, int64
from tpy import int64 as wide

K: Final[int32] = 7


@dataclass
class D:
    b: int64 = -int64(5)  # tpyc: ok
    x: int64 = field(default=wide(7))  # tpyc: ok
    a: int64 = int64(K)  # tpyc: ok
    w: int64 = 0


@dataclass
class DU:
    # A dataclass with its own __init__ keeps the field initializer.
    x: int64 = field(default=-wide(5))  # tpyc: ok

    def __init__(self) -> None:
        pass


class U:
    # A `field(default=...)`-free class with its own __init__ keeps the
    # field initializer.
    x: int64 = wide(8)  # tpyc: ok

    def __init__(self) -> None:
        pass


@dataclass
class DF:
    y: int32 = 0
    # A float field defaulted by an int32 constructor holds the float of
    # it, as `self.f = int32(2147483647)` does; filling `f` while `y` is
    # passed converts the same value, never back to int32.
    f: float = int32(2147483647)  # tpyc: ok


class DFTwin:
    f: float

    def __init__(self) -> None:
        self.f = int32(2147483647)


def main() -> None:
    # float(): CPython's int32 stub keeps an int where TPy holds the float.
    print("dataclass-float", float(DF(y=1).f), float(DF().f),
          float(DFTwin().f))  # tpyc: ok
    d = D(w=2)  # tpyc: ok
    print("dataclass", d.b, d.x, d.a, d.w, D().b, U().x, DU().x)
