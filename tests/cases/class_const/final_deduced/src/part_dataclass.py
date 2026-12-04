# A bare `Final` in a dataclass is a class constant in TPy and an instance
# field under CPython: warned. `ClassVar[Final]` is a constant in both
# (CPython 3.12 needs the annotations unevaluated for it).
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Final

from tpy import int32


@dataclass
class Counter:
    count: int32
    STEP: Final = 1  # tpyc: warning(/class constant in TPy, but CPython makes a `Final` in a dataclass an instance field/)


@dataclass
class Gauge:
    level: int32
    # Wrapped in ClassVar: a constant under CPython too, no warning.
    MAX: ClassVar[Final] = 9  # tpyc: ok


def main() -> None:
    c = Counter(3)
    g = Gauge(2)
    print("dataclass:", c.count, Counter.STEP, g.level, Gauge.MAX)
