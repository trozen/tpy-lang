# An enum re-exported under a new name and imported as `_`.
from __future__ import annotations

from reexport import Shade as _


def same(c: _) -> _:  # `_` is the enum `Color`
    return c


def main() -> None:
    print("reexport enum:", same(_.BLUE) == _.BLUE)
