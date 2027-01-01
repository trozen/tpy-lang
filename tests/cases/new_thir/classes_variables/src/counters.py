# Classes with variables that other modules use.
from typing import ClassVar, Final
from tpy import *

STEP: Final = 5


class Counter:
    count: ClassVar[int32] = 10
    number: int32

    def __init__(self) -> None:
        Counter.count += 1
        self.number = Counter.count


class Unmade:
    # Nobody makes an object of it.
    step: ClassVar[int32] = STEP


class Names:
    first: Final = "first, long enough for the heap"
    # Sema's own type of this one is that of a view.
    again: Final = first
    said: Final[str] = "said"
    view: Final[StrView] = "view, long enough for the heap"


LIMIT: Final = 9


class Limits:
    # The module's, as the class has none yet; then its own.
    high: ClassVar[int32] = LIMIT
    LIMIT: Final = 3
    low: ClassVar[int32] = -LIMIT


def up() -> int32:
    Counter.count += 100
    return Counter.count
