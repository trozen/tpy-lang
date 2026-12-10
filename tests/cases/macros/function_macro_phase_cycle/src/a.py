# Import-cycle member: its eager macros run once every member of the cycle
# has registered its declarations. It declares the alias, enum and
# annotated global its peer imports.
from enum import Enum
import b
from tpy import int32
from cyclemac import enter_self, swap

type Num = int32
limit: int32


class Color(Enum):
    RED = 1
    GREEN = 2


def set_limit() -> None:
    global limit
    limit = 5


def mark(section: str, n: int32) -> int32:
    print(section, "mark", n)
    return n


class Res:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Reordered:
    a: int32
    b: int32

    # Reordered by the macro: `b` first.
    @swap
    def __init__(self, section: str) -> None:
        self.a = mark(section, 1)
        self.b = mark(section, 2)


class Manager:
    p: Res
    section: str

    def __init__(self, section: str) -> None:
        self.p = Res(3)
        self.section = section

    # Written to lend a fresh object; the macro makes it lend `self.p`.
    @enter_self
    def __enter__(self) -> Res:
        return Res(9)

    # Reads the manager's own `p`: a write through the lent `p` shows here
    # only if `__enter__` lent it rather than a copy.
    def __exit__(self, et, ev, tb) -> None:
        print(self.section, "exit", self.p.v)


def peer_total() -> int32:
    return b.make()


def builder_record() -> int32:
    # The peer's builder-emitted record, read by qualified name.
    return b.Exported(2).x + b.exported_fn()  # tpyc: ok


def written_record() -> int32:
    # Its hand-written twin.
    return b.Written(2).x + 7  # tpyc: ok
