# `X = A | B` over names a star or an import makes `type` aliases: an alias
# is a type arm, so the statement is a union alias.
from aliases import *
from aliases import Count as Total

Shape = Circle | bytes
Both = str | bytes
Named = Total | None


def grow(x: Shape) -> None:
    if isinstance(x, Circle):
        x.r += 1


def show(x: Both) -> None:
    print("both arms aliases:", x)


def main() -> None:
    c = Circle(1)
    grow(c)
    print("class or alias:", c.r)
    show(7)
    n: Named = 3
    print("imported alias or None:", n)
