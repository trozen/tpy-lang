# An imported int64 alias as `_` beside a local enum of its name.
from __future__ import annotations

from enum import Enum

from defs import Count as _


class Count(Enum):
    A = 1


def main() -> None:
    c: _ = 5000000000  # `_` is the imported int64 alias
    print("_ enum:", c, Count.A.value)
