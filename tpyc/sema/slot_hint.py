"""A type hint that knows which of its positions an inferred local decides.

A hint is DECLARED where the source spells the slot's type -- an annotation,
a parameter, a return type -- and converts what it receives there (an int
bound at a `float` slot becomes a float). It is INFERRED where the type is
only an unannotated local's own type, reached through a reassignment
(`x = 0.5; x = ...`) and, from there, through a call's return into the type
parameters it binds: such a position still types what the value leaves
open (a float literal's width, a lambda's parameters, a generic call's type
argument) but converts nothing, since CPython keeps each value's own type.

One hint can mix the two: `def f[T](p: tuple[T, float]) -> T` called under
an inferred `int32` hint gives its argument the hint `tuple[int32, float]`
whose first element is inferred and whose second is declared. So a hint is
the substituted `type` plus the unsubstituted `pattern` it came from; the
positions of `pattern` that are one of the `seeded` type params are the
inferred ones. A wholly inferred hint (the reassigned local's own type) is
the same shape with a placeholder type param as its whole pattern.

An overload candidate the inferred local's type alone would pick hands each
argument its declared parameter type as a FILL-ONLY hint (`SlotHint.fill`):
wholly inferred, and bound to the one argument node it types
(`fill_node`). It fills only what nothing else types there -- a literal's
or empty constructor's open positions, a generic call's or construction's
unbound type parameters -- and no node nested in the argument sees it
(`SemanticContext.slot_hint_at`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import Callable, NamedTuple, TYPE_CHECKING

from .type_join import peel_value
from ..typesys import (ANY, AnyType, CallableType, NominalType, OptionalType,
                       TpyType, TupleType, TypeParamRef, UnionType,
                       contains_hole, contains_type_param, type_param_names,
                       unwrap_qualifiers)

if TYPE_CHECKING:
    from ..parse import TpyExpr
    from ..typesys import RecordInfo

# The type param a wholly inferred hint's pattern consists of.
_LOCAL = TypeParamRef("<inferred local>")


class PatternParam(Enum):
    """The state of a type param a hint's `shape` or `pattern` names."""
    # An inferred local decides the position: it types, converts nothing.
    SEEDED = auto()
    # Still being inferred (a generic call's own type param, a declaration's
    # `_`): the position types nothing, and the hint has no whole type.
    OPEN = auto()


class HintKind(Enum):
    # Every position converts what it receives.
    DECLARED = auto()
    # The positions of `pattern` naming a `seeded` type param convert
    # nothing; the others are declared.
    INFERRED = auto()


@dataclass(frozen=True, eq=False)
class NodeBinding:
    """What a hint carries for one argument node alone. A `fill` binding
    makes the hint fill-only (`SlotHint.fill`): it types `node` and no
    other. Otherwise the hint is in force as usual, and only fitting a
    function named at `node` to a generic call's callable parameter reads
    the binding: the callee's type parameters the call is still inferring
    (the hint's own OPEN params, `SlotHint.open_params`), the only slot
    positions any type fits at (an enclosing function's `T` is a type
    there), and the slot's parameter positions at which the call hands
    over each element it passes (`element_fed_positions`). `fed`: the
    parameter positions at which a truth test's callback is handed the
    value in its storage form (`LambdaParamSite.element_fed`)."""
    node: TpyExpr | None
    fill: bool = False
    owning: frozenset[int] = frozenset()
    fed: frozenset[int] = frozenset()


_NO_BINDING = NodeBinding(None)


class ClassMember(NamedTuple):
    """The class member a slot is, reached through a receiver that
    substitutes the class's type parameters: `label` as a diagnostic names
    it (`'Lazy.f'`, `parameter 'f' of Lazy.reset`), `declared` its type as
    the class spells it, which is what its author changes."""
    label: str
    declared: TpyType

    @staticmethod
    def of(owner: RecordInfo, label: str,
           declared: TpyType) -> ClassMember | None:
        """`declared`, a member of the class `owner` declares it in, as a
        class member: only a callable slot naming `owner`'s type parameters
        reads differently through a receiver than as the class spells it.
        A bare `x: T` is no callable slot the class spells, whatever `T`
        is instantiated at."""
        if not owner.type_params or not contains_type_param(
                declared, set(owner.type_params)):
            return None
        if not isinstance(peel_value(declared)[0], CallableType):
            return None
        return ClassMember(label, unwrap_qualifiers(declared))


@dataclass(frozen=True)
class SlotHint:
    # The hint's structure; may name OPEN params, which `type` never does.
    shape: TpyType
    # INFERRED only: the unsubstituted form of `shape`.
    pattern: TpyType | None = None
    params: frozenset[tuple[str, PatternParam]] = frozenset()
    kind: HintKind = HintKind.DECLARED
    # The one argument node the hint carries something for alone
    # (`NodeBinding`); a callable-fit one is kept through every projection
    # (`map`), a fill-only one is not. Equality ignores it on purpose --
    # nothing compares or caches hints by scope.
    binding: NodeBinding | None = field(default=None, compare=False)
    # The class member the whole hint is the type of, for a refusal to
    # name; no projection (`map`) is that member.
    member: ClassMember | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        assert not contains_hole(self.shape), self.shape

    @property
    def seeded(self) -> frozenset[str]:
        return frozenset(n for n, s in self.params if s is PatternParam.SEEDED)

    @property
    def open_params(self) -> frozenset[str]:
        return frozenset(n for n, s in self.params if s is PatternParam.OPEN)

    @property
    def is_closed(self) -> bool:
        open_ = self.open_params
        return not open_ or not contains_type_param(self.shape, set(open_))

    @property
    def type(self) -> TpyType | None:
        """The whole type the hint gives its value; None while a position
        is still open (`PatternParam.OPEN`): only its closed parts type."""
        return self.shape if self.is_closed else None

    @staticmethod
    def open(shape: TpyType, open_params: frozenset[str],
             base: SlotHint | None = None) -> SlotHint | None:
        """`shape`, naming the `open_params` still being inferred: no hint
        when it is wholly one of them. `base` gives its provenance."""
        if isinstance(shape, TypeParamRef) and shape.name in open_params:
            return None
        hint = base if base is not None else SlotHint.declared(shape)
        return replace(hint, shape=shape, params=hint.params | frozenset(
            (n, PatternParam.OPEN) for n in open_params))

    def as_callable_fit(self, node: TpyExpr) -> SlotHint:
        """An open callable slot as a generic call's callable phase hands it
        to the argument `node`: declared, its open params the positions
        the fit still infers."""
        b = self.binding
        return self.fitting(
            node, self.open_params,
            b.owning if b is not None and not b.fill else frozenset(),
            declared=True)

    @staticmethod
    def declared(t: TpyType) -> SlotHint:
        return SlotHint(t)

    @staticmethod
    def inferred_local(t: TpyType) -> SlotHint:
        """`t` decided wholly by an inferred local: the reassigned
        unannotated local's own type."""
        return SlotHint(t, _LOCAL, _seeds(frozenset({_LOCAL.name})),
                        HintKind.INFERRED)

    @staticmethod
    def fill(t: TpyType, node: TpyExpr) -> SlotHint:
        """An overload's declared parameter type `t` for the argument
        `node`, typing it as an inferred local's type would, but only
        where nothing else does."""
        return replace(SlotHint.inferred_local(t),
                       binding=NodeBinding(node, fill=True))

    @property
    def is_fill(self) -> bool:
        return self.binding is not None and self.binding.fill

    @property
    def fill_node(self) -> TpyExpr | None:
        """The one node a fill-only hint types."""
        return self.binding.node if self.is_fill else None

    def retarget(self, node: TpyExpr) -> SlotHint:
        """This fill-only hint for `node` instead: an operand whose value
        is the value of the node it was for."""
        assert self.binding is not None
        return replace(self, binding=replace(self.binding, node=node))

    def as_local(self) -> SlotHint:
        """The hint without its fill-only scope: what the argument node's
        own analysis types its open positions under."""
        return replace(self, binding=None)

    @staticmethod
    def partly_inferred(t: TpyType, pattern: TpyType,
                        seeded: frozenset[str]) -> SlotHint:
        return SlotHint(t, pattern, _seeds(seeded), HintKind.INFERRED)

    @staticmethod
    def of(hint: SlotHint | TpyType | None) -> SlotHint | None:
        """A bare type is a declared hint."""
        if hint is None or isinstance(hint, SlotHint):
            return hint
        return SlotHint.declared(hint)

    @property
    def is_declared(self) -> bool:
        """Every position of the hint is declared."""
        return self.kind is HintKind.DECLARED or (
            self.kind is HintKind.INFERRED
            and not contains_type_param(self.pattern, set(self.seeded)))

    @property
    def inferred(self) -> bool:
        """The hint's top position is inferred as a whole."""
        return (self.kind is HintKind.INFERRED
                and isinstance(self.pattern, TypeParamRef)
                and self.pattern.name in self.seeded)

    def fitting(self, node: TpyExpr, open_params: frozenset[str],
                owning: frozenset[int], *, declared: bool = False,
                ) -> SlotHint:
        """This hint for the argument `node` of a call still inferring
        `open_params` (OPEN) and handing each element over at the callable
        positions `owning` (`NodeBinding`); `declared`: every closed
        position declared."""
        base = SlotHint(self.shape, member=self.member) if declared else self
        return replace(base, params=base.params | frozenset(
            (n, PatternParam.OPEN) for n in open_params),
            binding=NodeBinding(node, owning=owning))

    def callable_fit_at(self, node: TpyExpr) -> NodeBinding:
        """What fitting a function at `node` takes from the call; nothing
        for any node but the argument the hint was made for."""
        b = self.binding
        return (b if b is not None and not b.fill and b.node is node
                else _NO_BINDING)

    def map(self, fn: Callable[[TpyType], TpyType | None], *,
            peel: bool = False) -> SlotHint | None:
        """Project `type` and `pattern` together: `fn` takes the same part
        (an element, a type argument, a wrapper's inner type) of both, so
        the part keeps the provenance its position has, and answers None
        where a type has no such part. None when the TYPE has none. A
        callable-fit binding stays bound to its node; a fill-only one is
        dropped, since a part of the hint types no argument node. `peel`
        says `fn` only takes wrappers off (an optional's included), so the
        part is still the class member the hint is (`member`); any other
        part is not."""
        out = self._project(fn)
        if out is None:
            return out
        if peel and self.member is not None:
            out = replace(out, member=self.member)
        if self.binding is None or self.binding.fill:
            return out
        return replace(out, binding=self.binding)

    def _project(self, fn: Callable[[TpyType], TpyType | None],
                 ) -> SlotHint | None:
        t = fn(self.shape)
        if t is None:
            return None
        out = self._project_closed(fn, t)
        open_ = frozenset(n for n in self.open_params
                          if contains_type_param(t, {n}))
        if not open_:
            return out
        # A part landing on an open param is an open hint, never None:
        # a caller peeling wrappers dereferences what it gets.
        return replace(out, params=out.params | frozenset(
            (n, PatternParam.OPEN) for n in open_))

    def _project_closed(self, fn: Callable[[TpyType], TpyType | None],
                        t: TpyType) -> SlotHint:
        if self.kind is not HintKind.INFERRED:
            return SlotHint(t, kind=self.kind)
        if self.is_declared:
            return SlotHint.declared(t)
        if self.inferred:
            return SlotHint.partly_inferred(t, self.pattern, self.seeded)
        p = fn(self.pattern)
        if p is None:
            # The pattern's shape does not follow the type's; an inferred
            # reading refuses a mix rather than converting it silently.
            return SlotHint.inferred_local(t)
        return SlotHint.partly_inferred(t, p, self.seeded)

    def inferred_view(self) -> TpyType | None:
        """`type` with every declared position replaced by `Any`, which no
        int/float mix is found against -- or None when nothing is inferred.
        Comparing a value with this view finds exactly the mixes at the
        inferred positions."""
        if self.kind is not HintKind.INFERRED or self.is_declared:
            return None
        return _view(self.pattern, self.shape, set(self.seeded))


def _seeds(names: frozenset[str]) -> frozenset[tuple[str, PatternParam]]:
    return frozenset((n, PatternParam.SEEDED) for n in names)


# Projections for `SlotHint.map`: the part of a type, or None.

def type_arg(k: int) -> Callable[[TpyType], TpyType | None]:
    """The `k`-th type argument of a generic (a list's or set's element, a
    dict's key and value)."""
    def project(t: TpyType) -> TpyType | None:
        if not isinstance(t, NominalType) or k >= len(t.type_args):
            return None
        a = t.type_args[k]
        return a if isinstance(a, TpyType) else None
    return project


def element(k: int) -> Callable[[TpyType], TpyType | None]:
    """The `k`-th element of a tuple."""
    def project(t: TpyType) -> TpyType | None:
        return (t.element_types[k] if isinstance(t, TupleType)
                and k < len(t.element_types) else None)
    return project


def callable_return(t: TpyType) -> TpyType | None:
    return t.return_type if isinstance(t, CallableType) else None


def optional_inner(t: TpyType) -> TpyType | None:
    return t.inner if isinstance(t, OptionalType) else None


def aligned_children(p: TpyType, t: TpyType,
                     ) -> list[tuple[TpyType, TpyType]] | None:
    """The children of `p` and `t` paired by position, when both have the
    same shape; None otherwise. A union is never paired: substitution can
    merge or reorder its members."""
    if isinstance(p, UnionType) or isinstance(t, UnionType):
        return None
    pi, ti = p.inner_types(), t.inner_types()
    if not (type(p) is type(t) and pi and len(pi) == len(ti)
            and (not isinstance(p, NominalType)
                 or p.qualified_name() == t.qualified_name())):
        return None
    return list(zip(pi, ti))


def _view(p: TpyType, t: TpyType, seeded: set[str]) -> TpyType:
    if isinstance(p, TypeParamRef):
        return t if p.name in seeded else ANY
    if not contains_type_param(p, seeded):
        return ANY
    pairs = aligned_children(p, t)
    if pairs is None:
        # A shape the substitution did not keep: read it as inferred.
        return t
    return t.with_inner_types(tuple(_view(a, b, seeded) for a, b in pairs))


def params_at_inferred(pattern: TpyType, hint: SlotHint | None,
                       ) -> frozenset[str]:
    """The type params of `pattern` (a call's return type) that a match
    against `hint` binds at a position an inferred local decides."""
    view = hint.inferred_view() if hint is not None else None
    if view is None:
        return frozenset()
    out: set[str] = set()
    _collect_at_inferred(pattern, view, out)
    return frozenset(out)


def _collect_at_inferred(p: TpyType, v: TpyType, out: set[str]) -> None:
    if isinstance(v, AnyType):
        return
    p, v = unwrap_qualifiers(p), unwrap_qualifiers(v)
    if isinstance(p, TypeParamRef):
        out.add(p.name)
        return
    if isinstance(p, OptionalType) and not isinstance(v, OptionalType):
        # The matcher binds an Optional parameter's inner type to a bare
        # value; follow it the same way.
        _collect_at_inferred(p.inner, v, out)
        return
    pairs = aligned_children(p, v)
    if pairs is None:
        out.update(type_param_names(p))
        return
    for a, b in pairs:
        _collect_at_inferred(a, b, out)
