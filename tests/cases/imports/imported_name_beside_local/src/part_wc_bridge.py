# `_` imported through a module whose own `type` alias rebinds a class its
# star import bound under that name: `_` is the alias.
from __future__ import annotations

from bridge import Renamed as _


def main() -> None:
    b: _ = 5000000000  # `_` is the bridge's int64 alias
    print("_ bridge alias:", b)
