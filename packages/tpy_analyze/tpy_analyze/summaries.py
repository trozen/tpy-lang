"""What a call of each function does. Called functions come first, so one is looked at
once."""

from __future__ import annotations

from collections.abc import Iterable

from tpy_thir import FuncId, FunctionDecl, Global, Read, Store, Typing, needed_first, walk

from .does import NOTHING, Doing


def summaries(functions: Iterable[FunctionDecl], doing: Doing) -> None:
    """Fills `doing.named`, `looks` and `calls` for these functions, which have bodies."""
    bodies = {f.id: f for f in functions}
    looks: dict[FuncId, int] = dict.fromkeys(bodies, 0)
    calls: dict[FuncId, dict[FuncId, None]] = {id: {} for id in bodies}
    for id, f in bodies.items():
        typing = Typing(doing.index, f)
        for n in walk(f.statements):
            calls[id] |= dict.fromkeys(doing.runs(n, typing))
            if isinstance(n, Read) and isinstance(n.place, Global):
                looks[id] |= doing.shared.bits[n.place]
                doing.named.setdefault(n.place, set()).add(id)
            elif isinstance(n, Store) and isinstance(n.place, Global):
                doing.named.setdefault(n.place, set()).add(id)
    inside = {id: tuple(c for c in called if c in bodies) for id, called in calls.items()}
    for group, _ in needed_first(inside):
        # Functions that call each other do the same, each to what it is given: it may run all of
        # them.
        look = 0
        for id in group:
            look |= looks[id]
            for callee in calls[id]:
                look |= doing.looks.get(callee, 0)
        doing.looks.update(dict.fromkeys(group, look))
        # What a reference may refer to is asked with that, and only then what is done to it.
        does, again = NOTHING, []
        for id in group:
            here = doing.refers(bodies[id])
            for n in walk(bodies[id].statements):
                if any(func not in doing.calls for func in doing.runs(n, here.typing)):
                    again.append((n, here))
                else:
                    does |= doing.of_node(n, here)
            does = doing.seen_outside(does)
        before = None
        while does != before:
            # A function may give one of its group another object than it is given itself.
            before = does
            doing.calls.update({id: doing.of_one(does, bodies[id]) for id in group})
            for n, here in again:
                does |= doing.seen_outside(doing.of_node(n, here))
        doing.calls.update({id: doing.of_one(does, bodies[id]) for id in group})
