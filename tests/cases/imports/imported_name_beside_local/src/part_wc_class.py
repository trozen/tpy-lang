# An imported int64 alias as `_` beside a local class of its name.
from __future__ import annotations

from defs import Total as _
from tpy import int32


class Total:
    def __init__(self, v: int32) -> None:
        self.v = v


def main() -> None:
    n: _ = 5000000000  # `_` is the imported int64 alias
    print("_ class:", n, Total(3).v)
