# What the star imports of the other modules bring. `Shade`, `Alarm`, `Walker`,
# `TimeoutError`, `len` and `slice` take over a name the importing module or `builtins` has.
import kept as tray
from enum import Enum
from typing import Protocol
from tpy import dynamic, int32


class Shade(Enum):
    DARK = 1


class Alarm(Enum):
    LOUD = 1


@dynamic
class Walker(Protocol):
    def step(self) -> int32: ...


class TimeoutError:
    def __init__(self, v: int32) -> None:
        self.v = v


class Guard:
    held: TimeoutError

    def __init__(self, v: int32) -> None:
        self.held = TimeoutError(v)

    def __enter__(self) -> TimeoutError:
        return self.held

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.held.v += 100


class slice:
    pass


def len(s: str) -> int32:
    return 42


def unrelated() -> int32:
    return 1
