# An imported int64 alias as `_` beside a local float alias of its name.
from __future__ import annotations

from defs import Wide as _

type Wide = float


def wide() -> _:  # `_` is the imported int64 alias
    x: _ = 5000000000
    return x


def main() -> None:
    print("_ alias:", wide())
