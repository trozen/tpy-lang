__tpy__ = {"mod": "ext"}
# Per-call value-type defaults at the @export boundary: an omitted argument
# of an exposed value class is built by the glue at each call, plain and at
# an Optional slot (whose default is its payload, not None).
import enum
from tpy import ValueType, int64
from tpy.extern import export


@export
class Dur(ValueType):
    ms: int64

    def __init__(self, s: int64) -> None:
        self.ms = s * 1000


@export
def wait(d: Dur = Dur(20)) -> int64:  # tpyc: ok
    return d.ms


@export
def maybe(d: Dur | None = Dur(20)) -> int64:  # tpyc: ok
    return d.ms if d is not None else -1


@export
class Color(enum.Enum):
    RED = 1
    GREEN = 2


# An exposed enum inside a tuple default: the glue's local spells it.
@export
def hue(t: tuple[Color, int64] = (Color.GREEN, 4)) -> int64:  # tpyc: ok
    return t[0].value * 10 + t[1]


# A tuple default whose element is constructed at each call (`str(4)`,
# which does not fold): the glue builds the tuple when it is omitted.
@export
def label(t: tuple[Color, str] = (Color.RED, str(4))) -> str:  # tpyc: ok
    return t[1] + str(t[0].value)
