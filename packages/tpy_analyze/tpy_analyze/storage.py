"""Whether a variable has a value of its own or looks at one that another variable holds. That is
asked of the types whose values are expensive to copy, such as `int` and `str`.

A parameter looks at the one it is given: whoever calls makes sure that this stays the same
until the function is done.

A local can look at the variable whose value it is given if it is stored to once, where it is
declared, and nothing writes that variable from there to the end of the list of statements that
the local lives in. The variable lives at least as long: it is named there, so its place is that
list or one around it. What is written before does not matter, nor what a later round of a loop
around that list writes: it has a new local. The variable of a loop over numbers counts, or gets
a copy of what does, so it always has its own.

A local can look at a field of an object as well, `s = p.name`, where nothing may write that
field of any object that `p` may be. One that does not live as long as the local is made after the
declaration, which is a write as well.

The view of a text or bytes can look at something else later, and a constant of these types is
there as long as the program. So a local or parameter that is stored to in several places needs
no value of its own either, if each store gives it a constant or the value of a variable that
nothing writes from the declaration of the local on, for a parameter in the whole function. To
point a view elsewhere is a write, too. Such a variable lives as long: one of a list further in
gets its value there, after the declaration, which is a write."""

from __future__ import annotations

from tpy_mir import MirResult, Storage
from tpy_thir import (
    FunctionDecl, Literal, Place, Read, Type, view_can_change,
)

from .does import Does, Doing
from .saves import Operands, costly
from .slots import Variables


def storage(doing: Doing, fn: FunctionDecl, variables: Variables, ran: Operands,
            result: MirResult) -> dict[Place, list[str]]:
    """Fills `storage` of one function, whose `slots` are there. Gives for each variable that
    others look at which ones do."""
    return _Storage(doing, fn, variables, ran, result).run()


class _Storage:
    def __init__(self, doing: Doing, fn: FunctionDecl, variables: Variables, ran: Operands,
                 result: MirResult) -> None:
        self.doing, self.fn, self.variables = doing, fn, variables
        self.ran, self.result = ran, result
        self.seen: dict[Place, list[str]] = {}

    def run(self) -> dict[Place, list[str]]:
        index = self.doing.index
        for p in self.fn.params:
            if costly(index, p.type):
                views = not self.variables.stores[p.name] or (
                    view_can_change(p.type) and self.only_looks(p.name, p.type, self.ran.whole))
                self.put(p.name, views)
        for v in self.fn.locals:
            if costly(index, v.type):
                self.put(v.name, self.local(v.name, v.type))
        return self.seen

    def put(self, name: str, views: bool) -> None:
        self.result.storage.put(name, Storage.VIEW if views else Storage.OWN)
        if views:
            for s in self.variables.given.get(name, ()):
                if isinstance(s.value, Read):
                    self.seen.setdefault(s.value.place, []).append(name)

    def local(self, name: str, t: Type) -> bool:
        if not self.variables.stores[name]:
            return False
        at = self.result.slots[name].at
        given = self.variables.all_given(name)
        # What cannot look at something else later has its one store at the declaration.
        return ((view_can_change(t) or [s.number for s in given or ()] == [at])
                and self.only_looks(name, t, self.ran.onward.get(at)))

    def only_looks(self, name: str, t: Type, onward: Does | None) -> bool:
        """Whether every store gives it a constant or what stays the same. `onward`: what is
        done in the list that it lives in, from its declaration on."""
        given = self.variables.all_given(name)
        if given is None or onward is None:
            return False
        return all(view_can_change(t) if isinstance(s.value, Literal) else isinstance(s.value, Read)
                   and not self.doing.may_change(onward, self.doing.of_node(
                       s.value, self.ran.here), self.ran.here) for s in given)
