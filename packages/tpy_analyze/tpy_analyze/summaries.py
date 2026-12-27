"""What a call of each function does. Called functions come first, so one is looked at
once."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence

from tpy_thir import Call, FuncId, FunctionDecl, Typing, walk

from .does import NOTHING, Does, Doing


def summaries(functions: Iterable[FunctionDecl], doing: Doing) -> None:
    """Fills `doing.calls` for these functions, which have bodies."""
    own: dict[FuncId, Does] = {}
    calls: dict[FuncId, dict[FuncId, None]] = {}
    for f in functions:
        does, calls[f.id], typing = NOTHING, {}, Typing(doing.index, f)
        for n in walk(f.statements):
            if isinstance(n, Call):
                calls[f.id][n.target.func] = None
            else:
                does |= doing.of_node(n, {}, typing)
        own[f.id] = does
    inside = {id: tuple(c for c in called if c in own) for id, called in calls.items()}
    for group in _groups(inside):
        # Functions that call each other do the same: each may run all of them. That
        # holds as long as what a function does is never about its parameters.
        does = NOTHING
        for id in group:
            does |= own[id]
            for callee in calls[id]:
                if callee in doing.calls:
                    does |= doing.calls[callee]
        doing.calls.update(dict.fromkeys(group, does))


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
