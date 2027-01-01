"""In which order things can stand that need each other."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TypeVar

T = TypeVar("T")


def needed_first(needs: Mapping[T, Iterable[T]]) -> list[tuple[tuple[T, ...], bool]]:
    """The keys of `needs` in groups, each group behind all that one in it needs: those that need
    each other, by way of others too, are in one, and everything else is alone. With each group
    goes whether it is such a circle; one that needs itself is one, too. The order is that of
    `needs` where nothing else is asked for, and always inside a group. What is no key is left
    out."""
    place = {x: k for k, x in enumerate(needs)}
    out: list[tuple[tuple[T, ...], bool]] = []
    # Of each that was met when that was, or the first one met that it leads back to.
    first: dict[T, int] = {}
    waiting: dict[T, None] = {}  # those without a group yet, in the order they were met
    in_itself: set[T] = set()
    todo: list[tuple[T, int, Iterator[T]]] = []

    def meet(x: T) -> None:
        todo.append((x, len(first), iter(needs[x])))
        first[x] = len(first)
        waiting[x] = None

    for root in needs:
        if root not in first:
            meet(root)
        while todo:
            x, met, rest = todo[-1]
            for y in rest:
                if y == x:
                    in_itself.add(x)
                elif y in place and y not in first:
                    meet(y)
                    break
                elif y in waiting:
                    first[x] = min(first[x], first[y])
            else:
                todo.pop()
                if first[x] == met:
                    group = [x]
                    while (y := waiting.popitem()[0]) != x:
                        group.append(y)
                    out.append((tuple(sorted(group, key=place.__getitem__)),
                                len(group) > 1 or x in in_itself))
                else:
                    above = todo[-1][0]
                    first[above] = min(first[above], first[x])
    return out
