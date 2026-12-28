"""Whether a variable has a value of its own or looks at one that another variable holds. That is
asked of the types whose values are expensive to copy, such as `int`.

A parameter looks at the one it is given: whoever calls makes sure that this stays the same
until the function is done. So it needs its own only where the function stores to it.

A local can look at the variable whose value it is given if it is stored to once, where it is
declared, and nothing writes that variable from there to the end of the list of statements that
the local lives in. The variable lives at least as long: it is named there, so its place is that
list or one around it. What is written before does not matter, nor what a later round of a loop
around that list writes: it has a new local. The variable of a loop over numbers counts, or gets
a copy of what does, so it always has its own."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from tpy_mir import MirResult, Storage
from tpy_thir import FunctionDecl, Index, expensive_to_copy


def storage(index: Index, fn: FunctionDecl, stores: Mapping[str, int], stays: Collection[int],
            result: MirResult) -> None:
    """Fills `storage` of one function, whose `slots` are there. `stores`: how many places store
    to each variable. `stays`: see `Operands`."""
    def looks(x: str) -> bool:
        return stores.get(x) == 1 and result.slots[x].at in stays

    for p in fn.params:
        if expensive_to_copy(index, p.type):
            result.storage.put(p.name, Storage.OWN if stores.get(p.name) else Storage.VIEW)
    for v in fn.locals:
        if expensive_to_copy(index, v.type):
            result.storage.put(v.name, Storage.VIEW if looks(v.name) else Storage.OWN)
