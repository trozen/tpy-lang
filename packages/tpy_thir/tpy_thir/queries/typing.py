"""The types a program has by its declarations: what the checker, the text form,
the analysis and the outputs all ask, decided here only."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from ..model.decls import SELF, FunctionDecl, ParamDecl, ParamKind, TypeParam
from ..model.nodes import (
    Block, Borrow, Call, Choose, Construct, Convert, Copy, Field, Global, Literal, Local, Logic,
    Node, Move, Op, Place, Pointee, Read, Value,
)
from ..model.types import (
    Bool, Borrowed, ClassId, ClassType, Ref, Type, TypeVar, lent_by, substitute, takes, target_of,
)
from .index import Index

Arg = Type | int


class Typing:
    """The types of the places and values of one function. None: the program is
    wrong there. Each node is worked out once, however often it is asked for."""

    def __init__(self, index: Index, fn: FunctionDecl | None,
                 type_params: tuple[TypeParam, ...] = ()) -> None:
        self.index = index
        self.locals: dict[str, Type] = {}
        if fn is not None:
            self.locals = {p.name: p.type for p in fn.params}
            self.locals.update((v.name, v.type) for v in fn.locals)
        self.type_params = {p.name: p for p in (fn.type_params if fn else type_params)}
        self.kinds = {n: p.kind for n, p in self.type_params.items()}
        if fn is not None and fn.id.owner is not None \
                and ClassId(fn.id.module, fn.id.owner) in index.protocols:
            self.kinds[SELF.name] = ParamKind.ANY
        # By id, since equal nodes would be compared as deep as they go; the
        # node is kept so that no other gets its id.
        self._known: dict[int, tuple[Node, Type | None]] = {}

    def place(self, p: Place) -> Type | None:
        return self._type(p)

    def value(self, v: Value) -> Type | None:
        return self._type(v)

    def _type(self, x: Place | Value) -> Type | None:
        known = self._known.get(id(x))
        if known is None:
            t = self._place(x) if isinstance(x, Place) else self._value(x)
            known = self._known[id(x)] = x, t
        return known[1]

    def _place(self, p: Place) -> Type | None:
        if isinstance(p, Local):
            return self.locals.get(p.name)
        if isinstance(p, Global):
            return self.index.globals.get(p)
        if isinstance(p, Field):
            of = self.place(p.place)
            return self.field_type(of, p.name) if isinstance(of, ClassType) else None
        if isinstance(p, Pointee):
            to = self.value(p.value)
            return to.target if isinstance(to, Ref) else None
        return None

    def readonly(self, p: Place) -> bool:
        """Whether the place is reached through a readonly reference."""
        while isinstance(p, Field):
            p = p.place
        to = self.value(p.value) if isinstance(p, Pointee) else None
        return isinstance(to, Ref) and to.readonly

    def _value(self, v: Value) -> Type | None:
        if isinstance(v, (Literal, Op, Convert, Call, Construct)):
            return v.type
        if isinstance(v, (Read, Move)):
            t = self.place(v.place)
            return lent_by(self.readonly(v.place), t) if t is not None else None
        if isinstance(v, Borrow):
            t = self.place(v.place)
            if t is None:
                return None
            return Ref(t, self.readonly(v.place))
        if isinstance(v, Copy):
            t = self.value(v.value)
            return t.target if isinstance(t, (Ref, Borrowed)) else None
        if isinstance(v, Logic):
            return Bool()
        if isinstance(v, Choose):
            return _either(self.value(v.a), self.value(v.b))
        if isinstance(v, Block):
            return self.value(v.value)
        return None

    # --------------------------------------------------------- type arguments

    def by_value(self, t: Type) -> bool:
        """Whether a `t` may be read, and is given itself where a `Borrowed` is
        due: a value that can be copied; a type parameter if it stands for one."""
        if isinstance(t, TypeVar):
            return self.kinds.get(t.name) is ParamKind.VALUE
        return not self.index.is_object(t) and self.index.copyable(t)

    def may_be_given(self, a: Arg, kind: ParamKind) -> bool:
        """Whether `a` may be put in for a type parameter of this kind."""
        given = self.kinds.get(a.name) if isinstance(a, TypeVar) else None
        if kind is ParamKind.NUMBER or given is ParamKind.NUMBER:
            return kind is given or (
                isinstance(a, int) and not isinstance(a, bool) and a >= 0)
        if not isinstance(a, Type):
            return False
        if kind is ParamKind.ANY or isinstance(a, TypeVar):
            return kind in (ParamKind.ANY, given)
        if kind is ParamKind.OBJECT:
            to = target_of(a)
            return self.index.is_object(to) if to is a else self.may_be_given(to, kind)
        return not isinstance(a, (Ref, Borrowed)) and not self.index.is_object(a)

    def in_call(self, t: Type, fn: FunctionDecl, type_args: Sequence[Arg]) -> Type:
        """`t` of the declaration of `fn`, at these type arguments."""
        put_in = _by_name(fn.type_params, type_args)
        owner = ClassId(fn.id.module, fn.id.owner or "")
        if owner in self.index.protocols:
            # A value whose class is hidden behind the protocol is what has it.
            put_in[SELF.name] = ClassType(owner, tuple(
                type_args[:len(self.index.protocols[owner].type_params)]))
        return substitute(t, put_in, self.by_value)

    def field_type(self, of: ClassType, name: str) -> Type | None:
        t = self.index.fields.get(of.id, {}).get(name)
        return (substitute(t, _by_name(self.index.classes[of.id].type_params, of.args),
                           self.by_value) if t is not None else None)

    def declared(self, v: Call) -> Type | None:
        """What the function says a call of it gives; None: that is not known."""
        fn = self.index.functions.get(v.target.func)
        if fn is None or len(v.type_args) != len(fn.type_params):
            return None
        new = v.target.new
        if new and not fn.params:
            return None
        t = target_of(fn.params[0].type) if new else fn.result
        return self.in_call(t, fn, v.type_args)

    # -------------------------------------------------------------- protocols

    def _asked_of(self, t: Type, name: str) -> Iterator[Type]:
        """What the methods of this name give that take nothing beside `self`,
        of the class or protocol `t` and of all that it extends."""
        todo, seen = [t], set()
        while todo:
            t = todo.pop()
            if not isinstance(t, ClassType) or t.id in seen:
                continue
            seen.add(t.id)
            for f in self.index.methods(t, name):
                if len(f.params) == 1:
                    yield self.in_call(f.result, f, t.args)
            p = self.index.protocols.get(t.id)
            if p is not None:
                put_in = _by_name(p.type_params, t.args)
                todo += [substitute(e, put_in, self.by_value) for e in p.extends]

    def handed_out(self, bound: Type | None) -> Type | None:
        """What a loop over something with this bound is given for good at every
        step; None: it only lends its elements, or no loop can go over it."""
        if bound is None:
            return None
        # One that steps itself needs no `__iter__`.
        for iterator in (bound, *self._asked_of(bound, "__iter__")):
            for step in self._asked_of(target_of(iterator), "__next__"):
                if not isinstance(step, (Ref, Borrowed)):
                    return step
        return None

    def given_whole(self, p: ParamDecl) -> Type | None:
        """The protocol that a parameter of this function is declared with, when
        it is given the very thing: neither lent it nor taking it over."""
        t = self.type_params.get(p.type.name) if isinstance(p.type, TypeVar) else None
        bound = t.bound if t is not None and not p.owned else None
        return bound if isinstance(bound, ClassType) and bound.id in self.index.protocols else None

    def wants_elements(self, p: ParamDecl) -> bool:
        """Whether a call has to say what happens to the elements of what it
        gives for this parameter: they are handed out for good, and may be
        objects."""
        step = self.handed_out(self.given_whole(p))
        return step is not None and not self.by_value(step)


def _by_name(params: Sequence[TypeParam], args: Sequence[Arg]) -> dict[str, Arg]:
    return dict(zip((p.name for p in params), args))


def _either(a: Type | None, b: Type | None) -> Type | None:
    """The type of a value that is one of two."""
    if a is None or b is None:
        return None
    return b if takes(b, a) else a if takes(a, b) else None
