# An imported class bound to `_`: `_` names the class, a parameter of it
# borrows the caller's object.
from __future__ import annotations

from kinds import Point as _


def bump(p: _) -> None:
    p.x += 1


def main() -> None:
    p: _ = _(4)
    bump(p)
    print("class:", p.x)
