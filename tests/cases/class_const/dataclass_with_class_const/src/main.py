# Class constants live separately from instance fields, so @dataclass-style
# synthesized __init__ does not include them. A `Final` not wrapped in
# `ClassVar` is an instance field under CPython, so @dataclass warns at it.
from dataclasses import dataclass
from typing import ClassVar as kind
from typing import Final
from tpy import int32


@dataclass
class Counter:
    count: int32
    label: str
    DEFAULT_STEP: Final[int32] = 1  # tpyc: warning(/'DEFAULT_STEP' is a class constant in TPy, but CPython makes a `Final` in a dataclass an instance field/)


class Limits:
    # A `Final` a dataclass inherits from a base that is not a dataclass is
    # a class attribute under CPython too: not warned.
    MAX_STEP: Final[int32] = 10  # tpyc: ok


@dataclass
class Bounded(Limits):
    value: int32


@dataclass
class Tagged:
    # A field without a value binds nothing in the class body, so the later
    # `kind` is still the imported `ClassVar`.
    kind: int32
    value: kind = 7  # tpyc: ok


def main() -> None:
    c = Counter(count=int32(0), label="hits")
    print(c.count)
    print(c.label)
    print(Counter.DEFAULT_STEP)
    b = Bounded(value=3)
    print("inherited:", b.value, Bounded.MAX_STEP, b)
    t = Tagged(kind=3)
    print("unbound wrapper name:", t, Tagged.value)


main()
