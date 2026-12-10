# A builder-emitted record's constructor: one keeps the order it is
# written in (fields listed b, a; constructor assigns a, b), the other is
# reordered by a function macro the builder attached to it.
from tpy import int32
from ctormac import Make


def mark(tag: str, n: int32) -> int32:
    print(tag, "mark", n)
    return n


def build() -> int32:
    m = Make()
    r = m.finish()
    return r


def main() -> None:
    w = MadeWritten(1)  # tpyc: ok
    print("builder_written", w.a, w.b)
    s = MadeSwapped(3)
    print("builder_swapped", s.a, s.b)
