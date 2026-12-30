"""What each reference of a function may refer to, and which bits its variables and objects
have. Two names may be one object: `q = p` copies nothing, so a store to `q.n` changes `p.n`.

A set of variables and fields is the bits of one number. What a caller can see too has the same
bits in every function (`Shared`):

  - each variable of a module;
  - each field of a class twice: of an object that the function is given, whichever one that
    is, and of an object that a variable of a module may refer to.

What a function has for itself comes after them, with a meaning in that function only: its
variables, and for each object that it holds itself the fields of that one object.

What a reference may refer to is one such number as well: the bit of the first field of each
object that it may be. The fields of a class are next to each other everywhere, so the bits of
one field of all these objects are that number moved up by the place of the field."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping

from tpy_thir import (
    AnyPath, Block, Borrow, Call, ClassId, ClassType, Copy, Field, FuncId, FunctionDecl,
    FunctionKind, Global, Index, Local, Path, Place, Pointee, Program, Read, Ref, Store, Type,
    Typing, Value, target_of, walk,
)


class Shared:
    """The bits that mean the same in every function of a program.

      `paths`: what the bit `1 << k` stands for, by `k`.
      `bits`: the bit of each variable of a module.
      `all`: every one of these bits.
      `given`, `module`: those of the fields of what a function is given, and of what the
          variables of modules may refer to. `apart`: how far each of the second is from the
          same one of the first.
      `first`, `size`: for each class where its fields start among those, and how many it has.
      `field`: of each field the place in its class.
      `holders`: for each class the variables of modules that refer to an object of it.
    """

    def __init__(self, program: Program) -> None:
        self.paths: list[Path | AnyPath] = [Path(g.place) for g in program.globals]
        self.bits: dict[Place, int] = {g.place: 1 << k for k, g in enumerate(program.globals)}
        self.first: dict[ClassId, int] = {}
        self.size: dict[ClassId, int] = {}
        self.field: dict[tuple[ClassId, str], int] = {}
        start = len(self.paths)
        fields: list[AnyPath] = []
        for c in program.classes:
            if c.native is None:
                self.first[c.id], self.size[c.id] = len(fields), len(c.known_fields)
                self.field |= {(c.id, f.name): k for k, f in enumerate(c.known_fields)}
                fields += [AnyPath(c.id, f.name) for f in c.known_fields]
                if not c.known_fields:
                    # An object without fields is one, too.
                    fields.append(AnyPath(c.id, ""))
        self.apart, self.start = len(fields), start
        self.paths += [*fields, *fields]
        self.given = ((1 << self.apart) - 1) << start
        self.module = self.given << self.apart
        self.all = (1 << len(self.paths)) - 1
        self.holders: dict[ClassId, int] = {}
        for g in program.globals:
            if isinstance(g.type, Ref) and isinstance(g.type.target, ClassType):
                c_id = g.type.target.id
                self.holders[c_id] = self.holders.get(c_id, 0) | self.bits[g.place]

    def an_object(self, c: ClassId) -> int:
        """Any object of the class that the function is given."""
        return 1 << self.start + self.first[c]

    def of_module(self, c: ClassId) -> int:
        """Any one that a variable of a module may refer to."""
        return self.an_object(c) << self.apart

    def given_to(self, fn: FunctionDecl) -> int:
        """Those of `given` that this function can be given. `self` of a constructor is an object
        of its own, and the call that makes it passes no argument for it."""
        found = 0
        for p in fn.params:
            if isinstance(p.type, Ref) and not is_new(fn, p.name):
                c = _class(p.type.target)
                found |= self.fields(self.an_object(c), c)
        return found

    def fields(self, objects: int, c: ClassId) -> int:
        """All fields of these objects."""
        return objects * ((1 << self.size[c]) - 1)

    def told(self, bits: int) -> list[Path | AnyPath]:
        """What these bits stand for, for whoever is not in this function."""
        return [self.paths[k] for k in set_bits(bits & self.all)]


def set_bits(bits: int) -> list[int]:
    """The number of each bit that is set."""
    # Numbers are as wide as the program is large, so each step on one costs that much.
    found, text = [], f"{bits:b}"[::-1]
    at = text.find("1")
    while at >= 0:
        found.append(at)
        at = text.find("1", at + 1)
    return found


class Refers:
    """The bits of one function, and what its references may refer to.

      `variables`: the bit of each parameter and local.
      `objects`: the first bit of each object that the function holds itself: a local or a
          parameter whose type is the class, and in a constructor `self`, which nobody else has
          yet. With it that of what a variable of a module may refer to, where one may be this
          object.
      `names`: for each reference what it may refer to, wherever it is stored in the function.
          The variables of modules that the function stores to are among them, with the objects
          that they get here.
      `owned`: the first bit and the class of each object that is a parameter. The caller may
          have another name for it, which is among what the function is given.
      `looks`: for each function that is called which variables of modules a call of it reads.
    """

    def __init__(self, shared: Shared, index: Index, fn: FunctionDecl,
                 looks: Mapping[FuncId, int]) -> None:
        self.shared, self.looks, self.typing = shared, looks, Typing(index, fn)
        types: dict[str, Type] = {p.name: p.type for p in fn.params}
        types |= {v.name: v.type for v in fn.locals}
        first = len(shared.paths)
        self.variables = {name: 1 << k for k, name in enumerate(types, first)}
        first += len(types)
        self.objects: dict[str, int] = {}
        self.names: dict[str | Global, int] = {}
        self.owned: list[tuple[int, ClassId]] = []
        self._holders: dict[int, str] = {}
        self._known: dict[int, int] = {}
        for name, t in types.items():
            new = is_new(fn, name)
            c = t.target if isinstance(t, Ref) and new else t
            if isinstance(c, ClassType) and c.id in shared.first:
                self.objects[name] = 1 << first
                self._holders[first] = name
                if name in {p.name for p in fn.params} and not new:
                    self.owned.append((first, c.id))
                first += max(shared.size[c.id], 1)
            if isinstance(t, Ref):
                self.names[name] = self.objects[name] if new else 0
        for p in fn.params:
            if isinstance(p.type, Ref) and p.name not in self.objects:
                self.names[p.name] = shared.an_object(_class(p.type.target))
        self._pass_on(fn)

    def _pass_on(self, fn: FunctionDecl) -> None:
        """What is stored in one name is what every name may refer to that gets it from there."""
        stores: list[tuple[str | Global, Value]] = []
        for s in walk(fn.statements):
            if isinstance(s, Store) and isinstance(self.typing.place(s.place), Ref):
                name = variable(s.place)
                assert name is not None
                stores.append((name, s.value))
                self.names.setdefault(name, 0)
        readers: dict[str | Global, list[int]] = {}
        for k, (_, v) in enumerate(stores):
            for n in walk(v):
                read = variable(n.place) if isinstance(n, Read) else None
                if read is not None:
                    readers.setdefault(read, []).append(k)
        todo, waits = deque(range(len(stores))), [True] * len(stores)
        while todo:
            k = todo.popleft()
            waits[k] = False
            name, v = stores[k]
            self._known.clear()
            found = self.names[name] | self.of(v)
            if found != self.names[name]:
                self.names[name] = found
                for j in readers.get(name, ()):
                    if not waits[j]:
                        waits[j] = True
                        todo.append(j)
        self._known.clear()
        shown = 0
        for g, objects in self.names.items():
            if isinstance(g, Global):
                shown |= objects
        # An object is of one class, and so is what its names may refer to.
        for name, objects in self.objects.items():
            if objects & shown:
                self.objects[name] = objects | self._of_module(self.typing.locals[name])
        for g, objects in self.names.items():
            if objects & shown:
                t = (self.typing.locals[g] if isinstance(g, str)
                     else self.typing.index.globals[g])
                self.names[g] = objects | self._of_module(t)

    def _of_module(self, t: Type) -> int:
        return self.shared.of_module(_class(target_of(t)))

    def of(self, v: Value) -> int:
        """What the reference `v` may refer to."""
        assert v.number is not None
        found = self._known.get(v.number)
        if found is None:
            found = self._known[v.number] = self._of(v)
        return found

    def _of(self, v: Value) -> int:
        if isinstance(v, Borrow):
            return self.at(v.place)
        if isinstance(v, Read) and isinstance(v.place, Local):
            return self.names[v.place.name]
        if isinstance(v, Block):
            return self.of(v.value)
        t = self.typing.value(v)
        if isinstance(v, Read) and isinstance(v.place, Global) and isinstance(t, Ref):
            return self._of_module(t) | self.names.get(v.place, 0)
        if isinstance(v, Call) and isinstance(t, Ref):
            c = _class(t.target)
            shown = self.looks[v.target.func] & self.shared.holders.get(c, 0)
            return self.passed(v).get(c, 0) | (self.shared.of_module(c) if shown else 0)
        raise TypeError(f"nothing says what this refers to: {v!r}")

    def at(self, p: Place) -> int:
        """Which objects a place that holds one may be."""
        if isinstance(p, Local):
            return self.objects[p.name]
        if isinstance(p, Pointee):
            return self.of(p.value)
        raise TypeError(f"nothing says which object this is: {p!r}")

    def held_by(self, objects: int) -> list[str]:
        """The variables that hold these objects, of those that the function holds itself."""
        return [self._holders[k] for k in set_bits(objects & ~self.shared.all)]

    def passed(self, call: Call) -> dict[ClassId, int]:
        """The objects of each class that a function can get at by what a call gives it. No field
        holds an object, so that is what the arguments refer to themselves."""
        found: dict[ClassId, int] = {}
        for a in call.args:
            t = self.typing.value(a)
            if isinstance(t, Ref):
                c = _class(t.target)
                found[c] = found.get(c, 0) | self.of(a)
        return found

    def held(self, p: Place) -> int:
        """The bits of what a place holds, all fields of an object among them."""
        if isinstance(p, Global):
            return self.shared.bits[p]
        if isinstance(p, Field):
            t = self.typing.place(p.place)
            assert t is not None
            return self.at(p.place) << self.shared.field[_class(t), p.name]
        t = self.typing.place(p)
        assert t is not None
        fields = self.shared.fields(self.at(p), t.id) if isinstance(t, ClassType) else 0
        return fields | (self.variables[p.name] if isinstance(p, Local) else 0)

    def copied(self, v: Copy) -> int:
        """The fields that a copy reads."""
        t = self.typing.value(v)
        assert t is not None
        return self.shared.fields(self.of(v.value), _class(t))

    def by_caller(self, bits: int, call: Call) -> int:
        """What a call of a function does with these bits, here: a field of what the function
        is given is that field of what the arguments refer to. What it has for itself is left
        out."""
        shared = self.shared
        given, out = bits & shared.given, bits & shared.all & ~shared.given
        if given:
            for c, objects in self.passed(call).items():
                first = shared.start + shared.first[c]
                touched = given >> first & (1 << shared.size[c]) - 1
                if touched:
                    # The fields of two objects are apart, so nothing is added to a bit twice.
                    out |= objects * touched
                    given ^= touched << first
            if given:
                raise ValueError(f"no argument of {call.target.func.name} has what the call"
                                 f" touches: {shared.told(given)}")
        return out

    def may_be(self, bits: int) -> int:
        """These, and the fields that may be the same ones: an object that the function is given
        may be one that a variable of a module refers to, and an object that is handed over may
        still have another name among what is given."""
        shared = self.shared
        found = bits | (bits & shared.given) << shared.apart
        found |= (bits & shared.module) >> shared.apart
        for first, c in self.owned:
            fields, given = (1 << shared.size[c]) - 1, shared.start + shared.first[c]
            found |= (bits >> first & fields) << given | (bits >> given & fields) << first
        return found


def is_new(fn: FunctionDecl, name: str) -> bool:
    """Whether the variable is `self` of a constructor."""
    return fn.kind is FunctionKind.INIT and name == "self"


def variable(p: Place) -> str | Global | None:
    """What stands for the variable that a place is, if it is one."""
    if isinstance(p, Local):
        return p.name
    return p if isinstance(p, Global) else None


def _class(t: Type) -> ClassId:
    if not isinstance(t, ClassType):
        raise TypeError(f"no class of objects: {t!r}")
    return t.id
