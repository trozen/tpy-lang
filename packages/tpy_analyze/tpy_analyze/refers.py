"""What each reference of a function may refer to, and which bits its variables and objects
have. Two names may be one object: `q = p` copies nothing, so a store to `q.n` changes `p.n`.

A set of variables and fields is the bits of one number. What a caller can see too has the same
bits in every function (`Shared`):

  - each variable of a module or class that is no constant;
  - each field of a class twice: of an object that the function is given, whichever one that
    is, and of an object that a variable of a module may refer to.

What a function has for itself comes after them, with a meaning in that function only: its
variables, and for each object that it holds itself the fields of that one object.

What a reference may refer to is one such number as well: the bit of the first field of each
object that it may be. The fields of a class are next to each other everywhere, so the bits of
one field of all these objects are that number moved up by the place of the field.

An object contains the objects that its fields hold. One that the function holds itself has one
block of bits: those of its own fields, then the block of each object in it, in the order of the
fields. So `o.i` is the bits of `o` moved up, by as much in every object of the class. Of what others
can see too, `o.i` is any object of its class: given, if `o` is, or of a module."""

from __future__ import annotations

from bisect import bisect_right
from collections import deque
from collections.abc import Mapping

from tpy_thir import (
    AnyPath, Block, Borrow, Call, ClassId, ClassType, Copy, Field, FuncId, FunctionDecl,
    FunctionKind, Global, Index, Local, Path, Place, Pointee, Read, Ref, Store, Type,
    Typing, Value, target_of, walk,
)


class Shared:
    """The bits that mean the same in every function of a program.

      `paths`: what the bit `1 << k` stands for, by `k`.
      `bits`: the bit of each variable of a module, none of a constant: nothing that runs can
          change one, whatever is not said about it.
      `all`: every one of these bits.
      `given`, `module`: those of the fields of what a function is given, and of what the
          variables of modules may refer to. `apart`: how far each of the second is from the
          same one of the first.
      `first`, `size`: for each class where its fields start among those, and how many it has.
      `field`: of each field the place in its class.
      `whole`: for each class how long the block of an object is that a function holds itself.
      `offset`: of each field with an object in it how far the block of that one is from the start.
      `holders`: for each class the variables of modules that an object of it can be reached by.
    """

    def __init__(self, index: Index) -> None:
        self.index, program = index, index.program
        changing = [g.place for g in program.globals if not index.is_constant(g.place)]
        self.paths: list[Path | AnyPath] = [Path(g) for g in changing]
        self.bits: dict[Place, int] = {
            **{g.place: 0 for g in program.globals}, **{g: 1 << k for k, g in enumerate(changing)}}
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
        self.whole: dict[ClassId, int] = {}
        self.offset: dict[tuple[ClassId, str], int] = {}
        for c_id in index.inner_first:
            length = max(self.size[c_id], 1)
            for name, held in index.object_fields[c_id]:
                self.offset[c_id, name] = length
                length += self.whole[held]
            self.whole[c_id] = length
        self._parts: dict[ClassId, tuple[tuple[int, ClassId], ...]] = {}
        self._given: dict[ClassId, int] = {}
        self.holders: dict[ClassId, int] = {}
        for g in program.globals:
            if isinstance(g.type, Ref) and isinstance(g.type.target, ClassType):
                for c_id in self.inside(g.type.target.id):
                    self.holders[c_id] = self.holders.get(c_id, 0) | self.bits[g.place]

    def inside(self, c: ClassId) -> tuple[ClassId, ...]:
        """The class, and those of all objects inside one of it, each once."""
        return c, *self.index.inside(c)

    def parts(self, c: ClassId) -> tuple[tuple[int, ClassId], ...]:
        """An object of the class that a function holds itself, and each one inside it: how far its
        block is from the start, and its class. There can be many more of them than classes, so this
        is asked only for an object that is there."""
        if c not in self._parts:
            found, todo = [], [(0, c)]
            while todo:
                at, of = todo.pop()
                found.append((at, of))
                todo += [(at + self.offset[of, name], held)
                         for name, held in self.index.object_fields[of]]
            self._parts[c] = tuple(found)
        return self._parts[c]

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
        """All fields of these objects, and of those inside them."""
        own = objects & ~self.all
        found = own * ((1 << self.whole[c]) - 1) if own else 0
        if objects & self.all:
            if c not in self._given:
                self._given[c] = sum(self.an_object(d) * ((1 << self.size[d]) - 1)
                                     for d in self.inside(c))
            found |= self.shared(objects, self._given[c])
        return found

    def shared(self, objects: int, given: int) -> int:
        """`given`, bits of what a function is given, as far as these objects are such ones, and
        the same bits of what the variables of modules refer to."""
        return ((given if objects & self.given else 0)
                | (given << self.apart if objects & self.module else 0))

    def in_field(self, objects: int, c: ClassId, name: str, held: ClassId) -> int:
        """The objects of the class `held` that are in this field of these."""
        own = objects & ~self.all
        return ((own << self.offset[c, name] if own else 0)
                | self.shared(objects, self.an_object(held)))

    def reached(self, objects: int, c: ClassId) -> dict[ClassId, int]:
        """These objects and those inside them, by their class."""
        found = {d: self.shared(objects, self.an_object(d)) for d in self.inside(c)}
        own = objects & ~self.all
        for at, d in self.parts(c) if own else ():
            found[d] |= own << at
        return found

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
      `made`: `self` of a constructor, if the function is one.
      `names`: for each reference what it may refer to, wherever it is stored in the function.
          The variables of modules that the function stores to are among them, with the objects
          that they get here.
      `owned`: the first bit and the class of each object that is a parameter, and of each inside
          it. The caller may have another name for it, which is among what the function is given.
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
        self.made: str | None = None
        self.names: dict[str | Global, int] = {}
        self.owned: list[tuple[int, ClassId]] = []
        # Where the block of each of these objects starts, in this order, and its variable.
        self._starts: list[int] = []
        self._holders: list[str] = []
        self._known: dict[int, int] = {}
        for name, t in types.items():
            new = is_new(fn, name)
            c = t.target if isinstance(t, Ref) and new else t
            if isinstance(c, ClassType) and c.id in shared.first:
                self.objects[name] = 1 << first
                if new:
                    self.made = name
                self._starts.append(first)
                self._holders.append(name)
                if name in {p.name for p in fn.params} and not new:
                    self.owned += [(first + at, d) for at, d in shared.parts(c.id)]
                first += shared.whole[c.id]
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
        # An object is of one class, and so is what its names may refer to. One that is shown in part
        # is shown as a whole: what else is in it has no other bits by which a module could have it.
        for name, objects in self.objects.items():
            t = self.typing.locals[name]
            block = self.shared.fields(objects, _class(target_of(t)))
            if block & shown:
                shown |= block
                self.objects[name] = objects | self._of_module(t)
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
        if isinstance(p, Field):
            c, held = (_class(self.typing.place(x)) for x in (p.place, p))
            return self.shared.in_field(self.at(p.place), c, p.name, held)
        raise TypeError(f"nothing says which object this is: {p!r}")

    def held_by(self, objects: int) -> list[str]:
        """The variables that hold these objects, of those that the function holds itself. One that
        is inside another object is held by the variable of the outermost one."""
        return list(dict.fromkeys(self._holders[bisect_right(self._starts, k) - 1]
                                  for k in set_bits(objects & ~self.shared.all)))

    def passed(self, call: Call) -> dict[ClassId, int]:
        """The objects of each class that a function can get at by what a call gives it: what the
        arguments refer to, and what is inside that."""
        found: dict[ClassId, int] = {}
        for a in call.args:
            t = self.typing.value(a)
            if isinstance(t, Ref):
                for c, objects in self.shared.reached(self.of(a), _class(t.target)).items():
                    found[c] = found.get(c, 0) | objects
        return found

    def held(self, p: Place) -> int:
        """The bits of what a place holds, all fields of an object among them."""
        if isinstance(p, Global):
            return self.shared.bits[p]
        if isinstance(p, Field):
            of = _class(self.typing.place(p.place))
            own = self.at(p.place) << self.shared.field[of, p.name]
        else:
            own = self.variables[p.name] if isinstance(p, Local) else 0
        t = self.typing.place(p)
        return own | (self.shared.fields(self.at(p), t.id) if isinstance(t, ClassType) else 0)

    def copied(self, v: Copy) -> int:
        """The fields that a copy reads."""
        return self.shared.fields(self.of(v.value), _class(self.typing.value(v)))

    def by_caller(self, bits: int, passed: Mapping[ClassId, int], func: FuncId) -> int:
        """What `func` does with these bits, here: a field of what it is given is that field of
        what it is `passed`. What it has for itself is left out."""
        shared = self.shared
        given, out = bits & shared.given, bits & shared.all & ~shared.given
        if given:
            for c, objects in passed.items():
                first = shared.start + shared.first[c]
                touched = given >> first & (1 << shared.size[c]) - 1
                if touched:
                    # The fields of two objects are apart, so nothing is added to a bit twice.
                    out |= objects * touched
                    given ^= touched << first
            if given:
                raise ValueError(f"nothing passed to {func.name} has what it touches:"
                                 f" {shared.told(given)}")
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


def _class(t: Type | None) -> ClassId:
    if not isinstance(t, ClassType):
        raise TypeError(f"no class of objects: {t!r}")
    return t.id
