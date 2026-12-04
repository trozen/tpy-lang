# An imported class as `_` beside a local protocol of its name.
from __future__ import annotations

from typing import Protocol

from defs import Point as _
from tpy import int32


class Point(Protocol):
    def f(self) -> int32: ...


def bump(p: _) -> _:  # `_` is the imported class, not the protocol
    p.x += 1
    return p


def main() -> None:
    p = _(1)
    q = bump(p)
    q.x += 1
    print("_ proto:", p.x, q.x)
