# Import-cycle peer of `a`: reads a's alias, enum and annotated global,
# and emits a record from a body builder that `a` reads.
from tpy import int32
import a
from a import Color, Num
from cyclemac import MakeExported


def scale(n: int32) -> Num:
    return n * 10


def peer_values() -> Num:
    c = Color.GREEN
    return scale(c.value) + a.limit


def make() -> int32:
    r = a.Reordered("peer")
    return r.a + r.b


class Written:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def emit() -> int32:
    # Emits `Exported` and `exported_fn` as module declarations of `b`.
    m = MakeExported()
    r = m.finish()
    return r
