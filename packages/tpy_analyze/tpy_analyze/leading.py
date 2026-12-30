"""Which stores of a constructor give the fields their first values before its body runs. What is
stored there needs no value that it has before: `P(int n) : n(n) {}`.

These are the first statements, as long as each stores the next field: C++ goes by the order of the
fields, which is the order of the stores (`ClassDecl.fields`). Of the new object such a value may
only read what is stored before it, nobody else may get hold of the object, and nothing in it may
need statements of its own. A parameter that has a copy of its own is there in the body only."""

from __future__ import annotations

from tpy_mir import MirResult, Storage
from tpy_thir import (
    Block, ClassId, Field, FunctionDecl, Index, Local, Node, Place, Pointee, Read,
    Store, new_object, walk,
)

_SELF = Pointee(Read(Local("self")))


def leading(index: Index, fn: FunctionDecl, result: MirResult) -> tuple[int, ...]:
    """The stores, by their numbers. All else that is answered about the function is there."""
    assert fn.id.owner is not None
    fields = index.classes[ClassId(fn.id.module, fn.id.owner)].known_fields
    copied = {name for name, how in result.storage.items() if how is Storage.OWN}
    saved = {key for key, k in result.saves.items() if k.operands}
    found: list[int] = []
    there: set[Place] = set()
    for s, field in zip(fn.statements, fields):
        if not (isinstance(s, Store) and s.place == Field(_SELF, field.name)
                and _can_lead(list(walk(s.value)), there, copied)
                and not any(_number(n) in saved for n in walk(s))):
            break
        found.append(_number(s))
        there.add(s.place)
    return tuple(found)


def _can_lead(nodes: list[Node], there: set[Place], copied: set[str]) -> bool:
    names = [n.name for n in nodes if isinstance(n, Local)]
    reads = sum(isinstance(n, Read) and n.place in there for n in nodes)
    return (names.count("self") == reads and copied.isdisjoint(names)
            and all(new_object(n) is not None for n in nodes if isinstance(n, Block)))


def _number(n: Node) -> int:
    return getattr(n, "number", -1)
