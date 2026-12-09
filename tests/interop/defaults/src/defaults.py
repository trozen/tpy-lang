__tpy__ = {"mod": "ext"}
# Default parameter values and keyword-only / positional-only params at the
# @export boundary: the wrapper's PyArg format carries `|` for the optional run,
# `$` for the keyword-only run, and an empty kwlist entry per positional-only
# param, so an omitted slot binds the default instead of dropping trailing args
# -- the case a Python caller creates by skipping an EARLIER defaulted param
# while passing a later one by keyword. Covers a default of every marshallable
# by-value shape (int/float/bool/str/bytes/tuple/enum/Final constant), a
# REQUIRED keyword-only param (which PyArg cannot express, so the glue
# NULL-checks it), defaults on a class __init__ and method, and a method
# default naming its class body's Final constant.
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Final

from tpy import int32, int64
from tpy.extern import export

STEP: Final[int64] = 7
ORIGIN: Final[tuple[int32, int32]] = (10, 20)


@export
class Color(IntEnum):
    RED = 0
    BLUE = 1


@export
def greet(name: str, greeting: str = "Hello", *, excited: bool = False) -> str:
    s = greeting + ", " + name
    if excited:
        s = s + "!"
    return s


@export
def advance(n: int64, by: int64 = STEP) -> int64:
    """A Final module constant as a default -- one shared constant, not a
    per-call rebuild."""
    return n + by


@export
def scale(x: float, factor: float = 0.5) -> float:
    return x * factor


@export
def tag(data: bytes = b"ab") -> int32:
    return len(data)


@export
def offset(at: tuple[int32, int32] = ORIGIN) -> int32:
    return at[0] + at[1]


@export
def paint(shade: Color = Color.BLUE) -> int32:
    return 100 if shade == Color.BLUE else 200


@export
def combine(a: int64, *, b: int64, c: int64 = 5) -> int64:
    """`b` is keyword-only and REQUIRED -- `$` is only legal after `|`, so the
    wrapper parses it as optional and reports the omission itself."""
    return a * 100 + b * 10 + c


@export
def blend(*, red: int64, green: int64, blue: int64) -> int64:
    """Three required keyword-only params: omitting all three exercises the
    report's 3+-name join, which uses an Oxford comma like CPython's."""
    return red * 10000 + green * 100 + blue


@export
def initial(text: str, idx: int32 = 0, /) -> str:
    """Both params are positional-only: their kwlist entries are empty, so
    CPython refuses to match them by name."""
    return text[idx]


@export
class Counter:
    n: int64
    step: int64

    def __init__(self, n: int64 = 0, *, step: int64 = 1) -> None:
        self.n = n
        self.step = step

    def bump(self, by: int64 = 1, *, twice: bool = False) -> int64:
        self.n = self.n + by * self.step
        if twice:
            self.n = self.n + by * self.step
        return self.n


@export
class Base:
    lo: int64
    hi: int64
    scale: int64

    # `scale`'s default trails the required `hi` on purpose: a default placed
    # BEFORE a required keyword-only param does not currently build (a
    # plain-TPy limitation tracked in BUGS.md, unrelated to the boundary).
    def __init__(self, lo: int64, *, hi: int64, scale: int64 = 2) -> None:
        self.lo = lo
        self.hi = hi
        self.scale = scale

    def span(self) -> int64:
        return (self.hi - self.lo) * self.scale


@export
class Derived(Base):
    """Inherits Base's __init__ rather than declaring its own, so the glue
    binds tp_init against the ANCESTOR's params -- the default and the
    keyword-only marker have to survive that hop, or the wrapper would demand
    both args positionally."""


@export
class Pair:
    """The REQUIRED keyword-only path on the class sites: `__init__` returns
    -1 rather than the wrapper's null sentinel when the check trips, and the
    method wrapper is a third emit site again."""

    a: int64
    b: int64

    def __init__(self, *, a: int64, b: int64) -> None:
        self.a = a
        self.b = b

    def weigh(self, *, factor: int64) -> int64:
        return (self.a + self.b) * factor


@export
class Stride:
    """A method default naming a Final constant of its own class body: the
    glue sits outside the module's namespace, so it spells the constant
    through the module's."""

    WIDTH: Final[int64] = 11

    def __init__(self) -> None:
        pass

    def step(self, by: int64 = WIDTH) -> int64:
        return by * 2

    # The constant inside a conversion: the glue spells it qualified there
    # too.
    def shift(self, by: int64 = int64(WIDTH), back: int64 = 0) -> int64:
        return by * 100 + back


@export
def shadow(STEP: int64 = 12) -> int64:
    """A parameter named like a module constant: its default is its own."""
    return STEP


@export
def shadow_read(STEP: int64 = STEP) -> int64:
    """The default reads the module's constant the parameter shadows."""
    return STEP


@export
def widened(f: float = int32(2147483647)) -> float:
    """An int32 default at a float parameter: the float of the int32
    (halved, which CPython's int keeps exact as well)."""
    return f / 2


@export
def hue(shade: Color | None = Color.RED) -> int32:
    """An optional enum default: the glue spells the member from the root
    namespace."""
    return -1 if shade is None else (1 if shade == Color.BLUE else 0)


@export
@dataclass
class Made:
    """A factory default at an optional field is the factory's fresh value
    ('') at the field, the constructor and the glue alike."""
    v: str | None = field(default_factory=str)
    y: int32 = 0


@export
@dataclass
class Root:
    x: int32 = 5
    o: int32 | None = 6


@export
@dataclass
class LeafA(Root):
    """Two subclasses inherit Root's defaults: each constructor's glue slot
    holds its own."""
    a: int32 = 1


@export
@dataclass
class LeafB(Root):
    b: int32 = 2
