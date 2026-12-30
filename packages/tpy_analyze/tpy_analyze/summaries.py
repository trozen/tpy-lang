"""What a call of each function does. Called functions come first, so one is looked at
once."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence

from tpy_thir import Call, FuncId, FunctionDecl, Global, Read, Store, walk

from .does import NOTHING, Doing


def summaries(functions: Iterable[FunctionDecl], doing: Doing) -> None:
    """Fills `doing.named`, `looks` and `calls` for these functions, which have bodies."""
    bodies = {f.id: f for f in functions}
    looks: dict[FuncId, int] = dict.fromkeys(bodies, 0)
    calls: dict[FuncId, dict[FuncId, None]] = {id: {} for id in bodies}
    for id, f in bodies.items():
        for n in walk(f.statements):
            if isinstance(n, Call):
                calls[id][n.target.func] = None
            elif isinstance(n, Read) and isinstance(n.place, Global):
                looks[id] |= doing.shared.bits[n.place]
                doing.named.setdefault(n.place, set()).add(id)
            elif isinstance(n, Store) and isinstance(n.place, Global):
                doing.named.setdefault(n.place, set()).add(id)
    inside = {id: tuple(c for c in called if c in bodies) for id, called in calls.items()}
    for group in _groups(inside):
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
                if isinstance(n, Call) and n.target.func not in doing.calls:
                    again.append((n, here))
                else:
                    does |= doing.of_node(n, here)
            does = doing.seen_outside(does)
        before = None
        while does != before:
            # A function may give one of its group another object than it is given itself.
            before = does
            each = {id: doing.of_one(does, bodies[id]) for id in group}
            for call, here in again:
                does |= doing.seen_outside(doing.of_call(each[call.target.func], call, here))
        doing.calls.update({id: doing.of_one(does, bodies[id]) for id in group})


def _groups(calls: Mapping[FuncId, Sequence[FuncId]]) -> Iterator[Sequence[FuncId]]:
    """The functions in groups that call each other, a group after all that it calls:
    the strongly connected components, as Tarjan finds them."""
    turn: dict[FuncId, int] = {}
    # The earliest function on `path` that one leads back to, by its turn.
    back: dict[FuncId, int] = {}
    path: dict[FuncId, None] = {}
    todo: list[tuple[FuncId, Iterator[FuncId]]] = []

    def enter(f: FuncId) -> None:
        turn[f] = back[f] = len(turn)
        path[f] = None
        todo.append((f, iter(calls[f])))

    for start in calls:
        if start not in turn:
            enter(start)
        while todo:
            f, rest = todo[-1]
            callee = next(rest, None)
            if callee is None:
                todo.pop()
                if todo:
                    caller = todo[-1][0]
                    back[caller] = min(back[caller], back[f])
                if back[f] == turn[f]:
                    group = [path.popitem()[0]]
                    while group[-1] != f:
                        group.append(path.popitem()[0])
                    yield group
            elif callee not in turn:
                enter(callee)
            elif callee in path:
                back[f] = min(back[f], turn[callee])
