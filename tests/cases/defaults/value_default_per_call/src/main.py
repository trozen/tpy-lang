# A parameter default constructing a value type from constants and `Final`
# names is evaluated at each call that omits it, at every position.
from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from tpy import ValueType, int64
from durs import Dur
import durs
import part_bind
import part_callers
import part_cross
import part_forms
import part_positions
import part_reads
import part_kwargs
import part_native_kwargs

SECS: Final[int64] = 20
# Arithmetic a default does not compute, named by a Final.
TWO_SECS: Final[int64] = SECS * 2
SECS_MS: Final[int64] = SECS * 1000
SECS_1: Final[int64] = SECS + 1


class Loc(ValueType):
    v: int64

    def __init__(self, v: int64) -> None:
        self.v = v


# free function: a same-module class, a stdlib value type, a tuple
def free(a: Loc = Loc(4), t: timedelta = timedelta(seconds=5),  # tpyc: ok
         p: tuple[Loc, int64] = (Loc(1), 2)) -> None:
    print("free", a.v, t.total_seconds(), p[0].v, p[1])


# free function: constructors of `Final` names -- this module's, one
# through its module, one naming arithmetic, as keyword arguments
def finals(d: Dur = Dur(SECS), m: Dur = durs.Dur(durs.BASE),  # tpyc: ok
           k: Loc = Loc(TWO_SECS), w: timedelta = timedelta(seconds=SECS)) -> None:
    print("finals", d.ms, m.ms, k.v, w.total_seconds())


# free function: an Optional, and constants beside it
def mixed(o: Dur | None = Dur(9), c: int64 = -1,  # tpyc: ok
          s: int64 = SECS_MS) -> None:
    print("mixed", o.ms if o is not None else -1, c, s)


class Clock:
    start: Dur

    def __init__(self, step: Dur = Dur(2)) -> None:  # tpyc: ok
        # constructor
        self.start = Dur(1)
        self.step = step

    # method
    def tick(self, by: Dur = Dur(5)) -> int64:  # tpyc: ok
        return self.start.ms + self.step.ms + by.ms


@dataclass
class Window:
    # dataclass field: a Final
    width: Dur
    height: int64 = SECS_1


def shadow_free(make_dur: int64) -> None:
    # A parameter named like the callee: the call fills `wait`'s defaults by
    # what they name where written.
    Dur = make_dur
    print("shadow", Dur, durs.wait(k=1))


def main() -> None:
    free()
    finals()
    mixed()
    c = Clock()
    print("clock", c.tick(), c.tick(Dur(1)))
    w = Window(Dur(8))
    print("window", w.width.ms, w.height, Window(Dur(1)).width.ms)
    shadow_free(4)
    part_bind.main()
    part_cross.main()
    part_forms.main()
    part_positions.main()
    part_reads.main()
    part_callers.main()
    part_kwargs.main()
    part_native_kwargs.main()


main()
# module statement: a global named like the class the filled default builds
Leaf = 5
print("module", part_callers.leafy() + Leaf)
