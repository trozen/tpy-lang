"""
TurboPython Type Operations

Type validation, substitution, and inference operations.
"""

from __future__ import annotations
import os
from dataclasses import dataclass, field, replace as dc_replace
from typing import Callable, Iterable, Iterator, Literal, Mapping, Sequence, TYPE_CHECKING

from ..typesys import (
    judged_of,
    _collapse_readonly_arg, make_cancellable,
    DeclaredParam, declared_param, requirement_declared_params,
    requirement_whole_readonly,
    native_storage_arg, own_arg_is_identity,
    call_result_form,
    attach_type_param_bounds,
    same_class,
    canonical_readonly, settled_substitution, substitute_self, substitute_types_unsettled,
    inner_type_param_refs,
    named_class_types,
    TpyType, TypeParamRef, NominalType, RecursiveAliasInstanceType, PtrType, is_readonly_ptr, OwnType, ReadonlyType, AutoReadonlyType, AutoOwnType, InteriorMutableType,
    bound_as_spelled, make_array, make_list, PendingListType, PendingViewType, GenExprType, SelfType, OptionalType, UnionType,
    TupleType, FinalType, ClassVarType, try_unwrap_class_constant,
    IntLiteralType, FloatLiteralType, LiteralType, TypeParamKind, BIGINT, NONE, UnknownElementType,
    is_value_type_bound,
    NoneType, VoidType, SendType, SyncType, unwrap_send_sync, substitute_inner_types,
    RecordInfo, FunctionInfo, ParamInfo, PropertyInfo, is_protocol_type, unwrap_readonly,
    unwrap_ref_type, unwrap_qualifiers, unwrap_own, RefType, is_dyn_protocol,
    is_polymorphic_class_type, is_dynamic_dispatch_inner,
    is_callable_type, is_integer_type, is_float_type,
    is_void_like_type,
    is_open_type_param_return, contains_type_param, coro_struct_owner,
    type_param_names,
    resolve_int_literals, INT_TYPE_ARG_MAX, unowned, replace_holes, hole_param,
    contains_unknown_element, view_owned_leaf, peel_slot,
    readonly_receiver_may_run, bind_view, total_subst,
)
from ..facts import records_unsolved
from ..coercions import resolve_coercion, CoercionContext, callable_value_fits
from .dyn_erasure import inherits_in_cpp
from ..diagnostics import SemanticError, nocopy_container_elem_error
from .. import qnames
from ..type_def_registry import (
    is_array, is_span, is_list, is_dict, is_set,
    is_enum_type, is_str_type, is_borrowing_view_type,
    get_type_def, find_factory_by_simple_name, protocol_info_of, is_subtype,
    is_fixed_int_type, protocol_ancestor_at, type_def_of,
)
from ..parse import TpyFunction, SourceLocation, ParseError
from ..parse.resolve_refs import promote_bare_nominals
from tpyc import modules as builtin_modules
from ..modules.type_resolution import (ITERABLE_PROTOCOL_QNAMES,
                                       adapter_contract,
                                       get_iterable_element_type)
from .arg_binding import positional_param_index
from .overloads import call_ranking, operand_param_type
from .slot_hint import SlotHint, params_at_inferred
from .type_join import NumKind, numeric_kind, path_reach
from .numeric_lattice import join_numeric
from .pending_num import leaves_as_numbers
from .bound_check import type_param_bound_error

# Each type parameter's known bounds (`declaration_bound_scope`).
BoundScope = Mapping[str, tuple[TpyType, ...]]
# A holed pattern with each hole a type parameter, and those by hole id.
HoleParams = tuple[TpyType, dict[int, TypeParamRef]]

if TYPE_CHECKING:
    from ..parse import TpyExpr, TpyStmt, WrittenAnnotation
    from .context import SemanticContext
    from .protocols import ProtocolChecker
    from .compatibility import TypeCompatibility
    from .default_judge import DefaultJudge


_HASHABLE = NominalType("Hashable", is_protocol=True)
_EQUATABLE = NominalType("Equatable", is_protocol=True)
VALUE_TYPE_PROTOCOL = NominalType("ValueType", is_protocol=True,
                                  _module_qname=qnames.VALUE_TYPE)
REFERENCE_TYPE_PROTOCOL = NominalType("ReferenceType", is_protocol=True,
                                      _module_qname=qnames.REFERENCE_TYPE)


def signature_may_return_borrow(fi: 'FunctionInfo') -> bool:
    """Whether a function's declared return type could carry a reference
    into an argument's storage. Own[T] hands over a fresh value and value
    types are copied out, so neither can borrow; views (str/StrView/
    BytesView/Span) are value types that DO reference foreign storage, and
    a tuple may carry borrow-form elements. Unresolved generics stay
    conservative.
    """
    ret = unwrap_ref_type(unwrap_readonly(fi.return_type))
    if isinstance(ret, (OwnType, VoidType, NoneType)):
        return False
    if is_str_type(ret) or is_borrowing_view_type(ret):
        return True
    if isinstance(ret, TupleType) or is_open_type_param_return(ret):
        return True
    return not ret.is_value_type()


def frame_yield_may_borrow(typ: TpyType) -> bool:
    """Whether a generator frame's yielded value can reference storage the
    frame does not own: a view, a pointer, a reference-type element handed
    out through the borrow slot, or a composite holding one. Unlike a
    function return, a yielded `str` is the owned string -- the view form is
    typed `StrView` there.
    """
    t = unwrap_ref_type(unwrap_readonly(typ))
    if isinstance(t, OwnType):
        return False
    if is_borrowing_view_type(t) or isinstance(t, PtrType):
        return True
    if isinstance(t, TupleType):
        return any(frame_yield_may_borrow(e) for e in t.element_types)
    if isinstance(t, OptionalType):
        return frame_yield_may_borrow(t.inner)
    if isinstance(t, UnionType):
        return any(frame_yield_may_borrow(m) for m in t.members)
    return not t.is_value_type()


def partial_substitute(typ: TpyType, subst: dict[str, TpyType]) -> TpyType:
    """Substitute known type params, preserve unknown TypeParamRefs as-is;
    the result is settled (`settled_substitution`)."""
    return settled_substitution(typ, substitute_types_unsettled(typ, subst))


def resolve_inferred_type_arg(
    t: "TpyType | int", literal: Callable[[TpyType], TpyType],
) -> "TpyType | int":
    """Resolve literal/pending types in an inferred type arg for codegen,
    an int literal to the type `literal` gives it.

    Inferred values can be ints (integer-kind type params, e.g. N in
    Array[T, N]) -- those pass through unchanged. A list literal is a
    `list` at any depth (`[[1]]` is `list[list[int32]]`), as the binding
    of the outer one is.
    """
    if isinstance(t, int):
        return t

    def close(x: TpyType) -> TpyType:
        if isinstance(x, PendingListType):
            return make_list(close(x.element_type))
        if isinstance(x, (IntLiteralType, FloatLiteralType)):
            return resolve_int_literals(x, literal)
        return x.map_inner_types(close)
    return close(t)


def _pending_view_classes(t: "TpyType | int") -> "TpyType | int":
    """`t` with each str/bytes local's undecided storage its class: the
    type the source spells for such a local (`tmp = p.strip()` is a `str`
    whose storage is decided later)."""
    if isinstance(t, int):
        return t
    if isinstance(t, PendingViewType):
        return t.family.owned_type
    return t.map_inner_types(_pending_view_classes)  # type: ignore[arg-type]


def _map_value_parts(
        t: "TpyType | int", path: tuple[int, ...],
        part: "Callable[[tuple[int, ...], TpyType], TpyType | None]",
) -> "TpyType | int":
    """`t` with `part(path, p)` in place of each part `p` it answers for,
    walking the parts a value's literal structure supplies, at their child
    paths (`type_join.path_reach`): a tuple's elements and a builtin
    container's element / key / value types by position, an Optional's or
    union's alternatives at the path of the whole, as is what a readonly or
    a `Send` / `Sync` marker wraps. A user class's type arguments are no
    such part."""
    if isinstance(t, int):
        return t
    replaced = part(path, t)
    if replaced is not None:
        return replaced
    if isinstance(t, (OptionalType, UnionType, ReadonlyType, SendType,
                      SyncType)):
        return t.map_inner_types(lambda x: _map_value_parts(x, path, part))  # type: ignore[arg-type,return-value]
    if isinstance(t, TupleType) or (isinstance(t, NominalType) and (
            is_list(t) or is_set(t) or is_dict(t) or is_array(t))):
        inner = t.inner_types()
        mapped = tuple(_map_value_parts(x, path + (i,), part)
                       for i, x in enumerate(inner))
        if all(a is b for a, b in zip(mapped, inner)):
            return t
        return t.with_inner_types(mapped)  # type: ignore[arg-type]
    return t


def _fills_none_arm(ptype: TpyType, arg_type: TpyType) -> bool:
    """A `None` argument at a `T | None` parameter, whatever slot wrappers
    it carries (`readonly[T | None]`, `Own[T | None]`), fills its None arm:
    it says nothing about `T` unless nothing else does
    (`TypeOperations._bind_none_arms`)."""
    return (isinstance(arg_type, NoneType)
            and isinstance(peel_slot(ptype), OptionalType))


def _none_payload_params(opt: OptionalType) -> frozenset[str]:
    """The type parameters the payload of Optional `opt` names, under
    its slot wrappers, nested Optionals and union members: a `None` at
    `opt` binds nothing when the matching may solve none of them."""
    return type_param_names(peel_slot(opt.inner))


def _none_filled_params(opt: OptionalType) -> set[str]:
    """The type parameters a `None` at Optional `opt` can be the payload
    of: a payload that is one under its slot wrappers (`T | None`),
    looked through a nested Optional and a union's members."""
    payload = peel_slot(opt.inner)
    members = (payload.members if isinstance(payload, UnionType)
               else (payload,))
    found: set[str] = set()
    for member in members:
        member = peel_slot(member)
        if isinstance(member, TypeParamRef):
            found.add(member.name)
        elif isinstance(member, OptionalType):
            found |= _none_filled_params(member)
    return found


def _optional_payload_params(t: TpyType) -> set[str]:
    """The type parameters a `None` at an Optional `t` spells, at any
    depth, can be the payload of (`_none_filled_params`)."""
    found: set[str] = set()
    stack = [t]
    while stack:
        current = stack.pop()
        if isinstance(current, OptionalType):
            found |= _none_filled_params(current)
        stack.extend(current.inner_types())
    return found


# A merge of two exact constraints that disagree (`P` and `Own[P]`).
_DISAGREE = object()


@dataclass(frozen=True)
class ConstraintOrigin:
    """Where an exact constraint on a type parameter came from: the index of
    the function parameter its argument binds and the position ("parameter"
    or "return") in that argument's callable signature."""
    param: 'int | None' = None
    position: 'str | None' = None
    slot: 'TpyType | None' = None


@dataclass(frozen=True)
class Disagreement:
    """Two exact constraints binding `name` to a borrow and to a new value."""
    name: str
    lent: 'TpyType'
    owned: 'TpyType'
    lent_at: ConstraintOrigin
    owned_at: ConstraintOrigin


@dataclass(frozen=True)
class ExactBorrow(TpyType):
    """An inferred entry only an exact position gave: a callable argument's
    declared parameter type or return that is not `Own` (`identity -> P`).
    Lives in an inference dict until `settle_inferred` unwraps it; never a
    type anything renders."""
    wrapped: TpyType

    def __str__(self) -> str:
        return str(self.wrapped)

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def inner_types(self) -> tuple[TpyType, ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple[TpyType, ...]) -> TpyType:
        return ExactBorrow(types[0])


# The test harness checks that no binder carrier (`ExactBorrow`) is inside
# a committed type (`assert_no_binder_carrier`).
_ASSERT_BINDER_CARRIERS = bool(os.environ.get("TPY_ASSERT_BINDER_CARRIERS"))


def assert_no_binder_carrier(t: 'TpyType | int', where: str) -> None:
    """Internal error when `t` holds a carrier that lives only inside an
    inference accumulator until `settle_inferred` (`ExactBorrow`)."""
    if not isinstance(t, TpyType):
        return
    stack = [t]
    while stack:
        cur = stack.pop()
        if isinstance(cur, ExactBorrow):
            raise AssertionError(
                f"binder carrier {cur!r} inside the committed type {t} "
                f"({where})")
        stack.extend(i for i in cur.inner_types() if isinstance(i, TpyType))


def _constraint_entry(arg: TpyType, was_owned: bool, exact: bool) -> TpyType:
    """The inferred entry an argument `arg` (its top-level `Own` already
    peeled, `was_owned` telling) records for a bare type parameter: an exact
    borrow `ExactBorrow(X)`, an exact owned `Own[X]`, a neutral one as it
    is. A value type is handed over by value whichever way it is declared,
    so its exact and neutral constraints are one."""
    if not exact or isinstance(arg, (UnknownElementType, IntLiteralType,
                                     FloatLiteralType, PendingListType,
                                     PendingViewType)):
        return arg
    core = arg.wrapped if isinstance(arg, RefType) else arg
    if was_owned and not _plain_value(core):
        return OwnType(core)
    if core.is_value_type():
        return core
    return ExactBorrow(core)


class InferenceBindings(dict):
    """An inference accumulator `match_type_with_inference` fills: the
    entry per type parameter, and the names whose binding `settle_inferred`
    keeps as written where a value's neutral `T` settles to its storage
    form -- the open `T` an emitted generic class's type argument gave
    (`Box[U]` against `Box[T]`, `class_args`) and the positions the program
    wrote (`Pair[T, _]`, explicit call type arguments, `spelled`). The
    provenance stays with the accumulator, so no entry carries it: a reader
    that never settles sees the plain `T`. Forks (`copy`) and merges
    (`update`) take it along; a plain `dict(...)` copy drops it.

    `solvable`, when not None, names the type parameters the matching may
    bind (a callee's own); any other one a pattern spells is rigid, the
    enclosing body's own parameter, and matches only itself.

    `callable_readonly` names the bindings only a callable argument's
    `readonly[X]` parameter (or a protocol conformer's readonly member
    parameter at a plain `x: T` requirement) gave so far: they bind the core
    `X`, since such a callable takes a plain `X` too; a firm `readonly[X]`
    source raises it to `readonly[X]`, and with no other source it stays
    `X`."""
    __slots__ = ('class_args', 'spelled', 'solvable', 'callable_readonly')

    def __init__(self, src: 'Mapping[str, TpyType | int] | None' = None,
                 *, solvable: 'Iterable[str] | None' = None) -> None:
        super().__init__(src or {})
        marked = isinstance(src, InferenceBindings)
        self.class_args: set[str] = set(src.class_args if marked else ())
        self.spelled: set[str] = set(src.spelled if marked else ())
        self.callable_readonly: set[str] = set(
            src.callable_readonly if marked else ())
        self.solvable: frozenset[str] | None = (
            frozenset(solvable) if solvable is not None
            else src.solvable if marked else None)

    def copy(self) -> 'InferenceBindings':
        return InferenceBindings(self)

    def subset(self, names: 'Iterable[str]') -> 'InferenceBindings':
        """The bindings of `names` only, with their provenance."""
        return InferenceBindings.like(
            self, {n: self[n] for n in names if n in self})

    @staticmethod
    def like(src: 'Mapping[str, TpyType | int]',
             items: 'Mapping[str, TpyType | int]') -> 'InferenceBindings':
        """`items` -- `src`'s bindings, each perhaps resolved further --
        with `src`'s provenance for the names it keeps."""
        out = InferenceBindings(items)
        if isinstance(src, InferenceBindings):
            out.class_args = src.class_args & out.keys()
            out.spelled = src.spelled & out.keys()
            out.callable_readonly = src.callable_readonly & out.keys()
            out.solvable = src.solvable
        return out

    def update(self, other: 'Mapping[str, TpyType | int]' = (),
               **kw: 'TpyType | int') -> None:
        super().update(other, **kw)
        for name in (*getattr(other, 'keys', lambda: ())(), *kw):
            self._take_provenance(name, other, name)

    def bind_as(self, name: str, src_name: str) -> None:
        """Bind `name` to `src_name`'s binding, provenance included."""
        self[name] = self[src_name]
        self._take_provenance(name, self, src_name)

    def _take_provenance(self, name: str, src: object, src_name: str) -> None:
        marked = isinstance(src, InferenceBindings)
        for mine, theirs in ((self.class_args,
                              src.class_args if marked else ()),
                             (self.spelled, src.spelled if marked else ()),
                             (self.callable_readonly,
                              src.callable_readonly if marked else ())):
            if src_name in theirs:
                mine.add(name)
            else:
                mine.discard(name)

    def __delitem__(self, name: str) -> None:
        super().__delitem__(name)
        self.class_args.discard(name)
        self.spelled.discard(name)
        self.callable_readonly.discard(name)

    def pop(self, name: str, *default: object) -> object:
        self.class_args.discard(name)
        self.spelled.discard(name)
        self.callable_readonly.discard(name)
        return super().pop(name, *default)


def note_class_arg(inferred: 'Mapping[str, TpyType | int]', name: str) -> None:
    """`name`'s binding is an open `T` a class argument gave
    (`InferenceBindings.class_args`)."""
    if isinstance(inferred, InferenceBindings):
        inferred.class_args.add(name)


def solves(inferred: 'Mapping[str, TpyType | int]', name: str) -> bool:
    """Whether the matching filling `inferred` may bind type parameter
    `name` (`InferenceBindings.solvable`)."""
    solvable = getattr(inferred, 'solvable', None)
    return solvable is None or name in solvable


def _match_value_arg(pt: 'TpyType | int', at: 'TpyType | int',
                     inferred: dict[str, 'TpyType | int']) -> bool:
    """Match the argument `at` at an integer position (`Array[T, N]`'s
    size, a class's `N: int`) against pattern argument `pt`: a solvable
    parameter there binds `at`, an int or the enclosing body's own integer
    parameter (`Array[int32, N]`); a rigid one matches only itself. A `_`
    at a class's position is solved here too, the resolver having no class
    parameter kinds to give it."""
    if isinstance(pt, TypeParamRef) and solves(inferred, pt.name) and (
            isinstance(at, int) or (isinstance(at, TypeParamRef)
                                    and at.kind == TypeParamKind.INT)):
        bound = inferred.get(pt.name)
        if bound is None:
            inferred[pt.name] = at
            return True
        return bound == at
    if isinstance(pt, TypeParamRef) or isinstance(at, TypeParamRef):
        return (isinstance(pt, TypeParamRef) and isinstance(at, TypeParamRef)
                and pt.name == at.name)
    return pt == at


def _bare_open_type_param(t: TpyType) -> bool:
    bare = unwrap_ref_type(t.wrapped if isinstance(t, ExactBorrow) else t)
    return type(bare) is TypeParamRef and bare.kind is TypeParamKind.TYPE


def _identity_arg_exact(arg: TpyType) -> bool:
    """Whether a class type argument (`own_arg_is_identity`) binds its
    parameter exactly: as written, `Own[X]` is `Own[X]`; any other type's
    neutral entry is the type itself, which an exact one would make a
    borrow (`ExactBorrow`) disagreeing with an owned value."""
    bare = unwrap_ref_type(arg)
    return isinstance(bare, OwnType) and not bare.is_plain()


def _protocol_positions(inferred: InferenceBindings, type_params: list[str],
                        class_args: 'set[int] | None',
                        soft_args: 'set[int] | None' = None,
                        ) -> list[TpyType | None]:
    """A protocol's arguments `inferred` binds, aligned to its
    `type_params`; the positions a class argument gave go to
    `class_args` (the caller binds them under its own names), those only a
    readonly member parameter gave (`InferenceBindings.callable_readonly`)
    to `soft_args`."""
    if class_args is not None:
        class_args.update(i for i, p in enumerate(type_params)
                          if p in inferred.class_args)
    if soft_args is not None:
        soft_args.update(i for i, p in enumerate(type_params)
                         if p in inferred.callable_readonly)
    return [inferred.get(p) for p in type_params]


def _plain_value(t: TpyType) -> bool:
    return OwnType(t).is_plain() and not contains_type_param(t)


def _constraint_core(t: TpyType) -> tuple[TpyType, str]:
    if isinstance(t, ExactBorrow):
        return t.wrapped, "exact"
    if isinstance(t, OwnType):
        return t.wrapped, "own"
    if isinstance(t, RefType):
        return t.wrapped, "neutral"
    return t, "neutral"


def _with_constraint_core(t: TpyType, core: TpyType) -> TpyType:
    """Entry `t` of its kind (`_constraint_core`) over `core` instead."""
    if isinstance(t, ExactBorrow):
        return ExactBorrow(core)
    if isinstance(t, (OwnType, RefType)):
        return type(t)(core)
    return core


def _merge_constraint_kinds(existing: TpyType, new: TpyType) -> 'TpyType | object | None':
    """The settled merge of two entries for one type parameter when their
    kinds differ over one type: an exact one wins over a neutral one, two
    exact ones that disagree on ownership refuse (`_DISAGREE`). None leaves
    the pair to the ordinary consistency rules."""
    if existing == new:
        return existing
    e_core, e_kind = _constraint_core(existing)
    n_core, n_kind = _constraint_core(new)
    if e_core != n_core:
        return None
    if e_kind == n_kind:
        return None if e_kind == "neutral" else existing
    if e_kind == "neutral":
        return new
    if n_kind == "neutral":
        return existing
    # An exact borrow against an exact `Own`: a value type is returned by
    # value either way.
    if e_core.is_value_type():
        return existing if e_kind == "own" else new
    return _DISAGREE


def settle_inferred(inferred: dict[str, 'TpyType | int'],
                    spelled: 'frozenset[str]' = frozenset()) -> None:
    """Settle the constraint kinds `match_type_with_inference` recorded into
    the committed type arguments: an exact borrow is its type, a plain
    `Own[X]` is `X`, a top-level borrow marker of a neutral one is dropped
    (`val_or_ref` is never a type argument), and a binding only neutral
    positions gave to an open type parameter of the enclosing body is that
    parameter's storage form (`Unowned(T)`), as the hand-written twin
    infers -- unless a class argument gave it
    (`InferenceBindings.class_args`), which is `T` as written. `spelled`
    names the positions the call wrote, which keep what they say; the
    accumulator keeps them (`InferenceBindings.spelled`), so settling
    settled bindings changes nothing."""
    if isinstance(inferred, InferenceBindings):
        inferred.spelled |= spelled & inferred.keys()
        spelled = spelled | inferred.class_args | inferred.spelled
    for name, t in list(inferred.items()):
        if not isinstance(t, TpyType):
            continue
        if isinstance(t, ExactBorrow):
            inferred[name] = t.wrapped
            continue
        if isinstance(t, OwnType) and t.is_plain():
            inferred[name] = t.wrapped
            continue
        if isinstance(t, RefType):
            t = t.wrapped
            inferred[name] = t
        if (name not in spelled and type(t) is TypeParamRef
                and t.kind is TypeParamKind.TYPE):
            inferred[name] = unowned(t)
    if _ASSERT_BINDER_CARRIERS:
        for name, t in inferred.items():
            assert_no_binder_carrier(t, f"settled binding '{name}'")


def to_owned_storage_form(typ: TpyType) -> TpyType:
    """Canonicalize an inference argument bound into an OWNED context.

    An owned slot -- an ``Own[T]`` parameter or a record constructor argument
    (records store fields by value) -- holds the storage form, never a borrow
    or a const view. A subscript of a non-value ``list[T]`` analyzes to the
    element *borrow form* (``Ref[T]``, recursing per-element for tuples), so
    without this an owned binding infers ``Ref[T]`` instead of ``T`` -- which
    then conflicts with the same param inferred as bare ``T`` elsewhere and
    defeats inference (e.g. ``Entry[Ref[T]]`` vs ``Entry[T]``). ``unwrap_ref_type``
    already recurses into tuples, so nested borrow elements are canonicalized
    too. Must NOT be used on the bare-param / Fn-return path, where ``Ref`` is
    deliberately preserved for reference passing (``map(identity, ...)``).
    Sibling rule for non-owned bare-T slots: ``to_bare_slot_form``."""
    return unwrap_readonly(unwrap_ref_type(typ))


def to_bare_slot_form(typ: TpyType) -> TpyType:
    """Canonicalize an inference argument bound into a bare-T template slot.

    Some generic positions render as bare ``T`` in C++ with no reference
    indirection of their own: ``varargs<T>`` elements (no val_or_ref
    indirection) and ``Ptr[T]`` pointees (the pointer already carries the
    indirection). A borrow leaking into such a slot renders as illegal
    ``varargs<T&>`` or redundant ``Ptr[T&]``, so strip ``Ref`` (recursing
    into tuples). Unlike ``to_owned_storage_form``, ``readonly`` is kept --
    it stays meaningful as constness in these slots. As there, the
    bare-param / Fn-return path must NOT use this: ``Ref`` is deliberately
    preserved there for reference passing."""
    return unwrap_ref_type(typ)


def post_substitute_hint(
    ptype: TpyType, subst: dict[str, TpyType],
) -> TpyType | None:
    """Substitute ``subst`` into ``ptype`` and unwrap to a usable hint shape.

    Strips Own/Readonly/Ref (via ``unwrap_qualifiers``) AND OptionalType so
    the hint reaches consumers (lambda ``is_callable_type`` check, literal
    branches, constructor LHS-hint preference) in a directly-usable inner
    shape -- an ``Optional[T]`` param accepts a bare T arg, so the hint that
    survives substitution should expose T to the inner record/function's seed.

    Returns None when the substitution is empty or leaves any unbound
    ``TypeParamRef`` -- callers fall back to hint-less analysis in that case.

    Shared by ``seeded_arg_hint`` (every call's argument, a construction's
    included) and ``ReturnSeed.arg_hint``.
    """
    if not subst:
        return None
    hint = _hint_shape(partial_substitute(ptype, subst))
    if contains_type_param(hint):
        return None
    return hint


def _hint_shape(t: TpyType) -> TpyType:
    """The shape ``post_substitute_hint`` hands a hint in: qualifiers and
    one ``Optional`` stripped."""
    t = unwrap_qualifiers(t)
    if isinstance(t, OptionalType):
        t = unwrap_qualifiers(t.inner)
    return t


@dataclass(frozen=True)
class ReturnSeed:
    """Type-param bindings a call's expected type pre-binds, and which of
    them an INFERRED local's type decided (`SlotHint`)."""
    subst: dict[str, TpyType] = field(default_factory=dict)
    seeded: frozenset[str] = frozenset()

    def with_explicit(self, type_params: 'Sequence[str]',
                      explicit: 'Sequence[TpyType | None] | None',
                      ) -> 'ReturnSeed':
        """Explicit type arguments override the seed and are declared."""
        if not explicit:
            return self
        subst, seeded = dict(self.subst), set(self.seeded)
        for tp, ta in zip(type_params, explicit):
            if ta is not None:
                subst[tp] = ta
                seeded.discard(tp)
        return ReturnSeed(subst, frozenset(seeded))

    def slot(self, pattern: TpyType, hint: TpyType) -> SlotHint:
        """The hint an argument gets whose parameter type is `pattern`,
        `hint` being `pattern` under this seed in the same shape: inferred
        exactly at the seeded type params it names. Every argument hint a
        seed builds goes through here."""
        if self.seeded and contains_type_param(pattern, set(self.seeded)):
            return SlotHint.partly_inferred(hint, pattern, self.seeded)
        return SlotHint.declared(hint)

    def arg_hint(self, ptype: TpyType) -> SlotHint | None:
        hint = post_substitute_hint(ptype, self.subst)
        return None if hint is None else self.slot(_hint_shape(ptype), hint)


def seeded_arg_hint(
    params: list[ParamInfo], slot: int | None, seed: ReturnSeed | None,
) -> SlotHint | None:
    """Per-arg ``expr_type_hint`` from a seeded type-param substitution.

    ``slot`` is the index of the parameter the argument binds
    (``ArgBinding.evidence`` / ``positional_param_index``): a ``*args``
    element binds the variadic parameter, whose element type (the
    ``Span[readonly[T]]`` packing stripped) is its target. Delegates to
    ``post_substitute_hint`` for the substitute+unwrap step.

    Returns None when the argument binds no parameter, or when
    ``post_substitute_hint`` rejects the result. Caller dispatches on None
    to fall back to hint-less arg analysis.
    """
    if seed is None or not seed.subst or slot is None:
        return None
    return seed.arg_hint(unwrap_ref_type(operand_param_type(params[slot])))


def open_type_hint(ptype: TpyType, seed: ReturnSeed,
                   open_params: Iterable[str]) -> SlotHint | None:
    """The hint a single known callee's argument at parameter type `ptype`
    is analyzed under: the seed substituted and the type params still
    being inferred (`open_params`) open (`SlotHint.open`), so the closed
    parts type their positions (`tuple[H, int64]`: the second element is
    an int64) and an open one types nothing. None when the parameter is
    wholly open."""
    open_ = frozenset(open_params) - frozenset(seed.subst)
    shape = _hint_shape(partial_substitute(ptype, seed.subst)
                        if seed.subst else ptype)
    return SlotHint.open(shape, open_, seed.slot(_hint_shape(ptype), shape))


def _is_useful_seed_binding(t: object) -> bool:
    """True iff ``t`` is a meaningful pre-binding for an LHS-hint seed.

    Filtered out:
    - "No info" placeholders (None/Void/Unknown from reassignment-narrowing
      LHS like ``x = None; x = f(...)``).
    - Transient pending markers (PendingViewType / PendingListType, which
      ``infer_type_params_for_function`` resolves post-arg-inference anyway).
    - Bare TypeParamRef from an enclosing generic scope: ``seeded_arg_hint``
      itself rejects hints containing TPRefs, but the same binding also
      flows into ``partial_inferred`` in ``_infer_arg_types``' Fn-bearing
      branch -- there it could be compared against concrete arg types and
      silently reject arg-derived evidence.
    - Plain ``int`` values from INT-kind type-param bindings (e.g. Array's
      ``N`` matched against a concrete length): ``partial_substitute``
      ignores INT-kind params (``map_inner_types`` filters them out), so
      they never substitute into per-arg hints, but they would still leak
      into ``partial_inferred`` and conflict with arg-derived ``N`` during
      Phase-2 array matching.
    - A static (non-``@dynamic``) protocol: the slot is any type that
      conforms, so it bounds the param rather than binding it.
    - ``IntLiteralType`` / ``FloatLiteralType`` literal markers: like the
      pending types, these are transient seed values that
      ``infer_type_params_for_function`` resolves post-arg-inference (to
      the default int/float type). Leaving them in the seed would pin a
      type param to a literal type before arg evidence widens it.
    """
    if isinstance(t, int):  # int-kind binding (Array[T, N])
        return False
    if (isinstance(t, NominalType) and is_protocol_type(t)
            and not is_dyn_protocol(t)):
        return False
    return not isinstance(
        t,
        (NoneType, VoidType, UnknownElementType, PendingViewType, PendingListType,
         TypeParamRef, IntLiteralType, FloatLiteralType),
    )


def _check_own_int_type_args(typ: NominalType, kinds: Sequence[TypeParamKind],
                             params: Sequence[str],
                             loc: SourceLocation | None) -> None:
    """Refuse an integer argument `typ` gives an INT parameter that the
    parameter cannot hold (`params` names them, where the declaration is
    known)."""
    for i, (arg, kind) in enumerate(zip(typ.type_args, kinds)):
        if (kind == TypeParamKind.INT and isinstance(arg, int)
                and not 0 <= arg <= INT_TYPE_ARG_MAX):
            name = params[i] if i < len(params) else f"#{i + 1}"
            raise SemanticError(
                f"integer type argument {name} = {arg} of '{typ.name}' is "
                f"out of range (0 to {INT_TYPE_ARG_MAX})", loc)


def int_type_param_as_type_error(name: str,
                                 loc: SourceLocation | None) -> SemanticError:
    """The refusal of integer type parameter `name` where a type is spelled."""
    return SemanticError(
        f"Integer type parameter '{name}' cannot be used as a type annotation",
        loc)


def check_type_arg_kind(typ: NominalType, kind: TypeParamKind, name: str,
                        arg: 'TpyType | int',
                        loc: SourceLocation | None) -> None:
    """Refuse a type argument `arg` of `typ` that its parameter `name`, of
    `kind`, cannot take: an integer parameter takes an integer or an integer
    type parameter, a type parameter a type."""
    int_param_ref = isinstance(arg, TypeParamRef) and arg.kind == TypeParamKind.INT
    if kind == TypeParamKind.INT:
        if isinstance(arg, int) or int_param_ref:
            return
        raise SemanticError(
            f"Type parameter '{name}' of '{typ.name}' requires an integer, "
            f"got {arg}", loc)
    if isinstance(arg, int):
        raise SemanticError(
            f"Type parameter '{name}' of '{typ.name}' requires a type, "
            f"got integer {arg}", loc)
    if int_param_ref:
        raise int_type_param_as_type_error(arg.name, loc)
    if not isinstance(arg, TpyType):
        raise SemanticError(
            f"Invalid type argument for '{name}' of '{typ.name}': {arg}", loc)


def protocol_bounds_in(scope: 'BoundScope') -> list[dict[str, NominalType]]:
    """The bounds each type parameter of `scope` carries, a type-parameter
    bound (`U: T`) followed to the bound it names: what `U` is known to
    satisfy. A ref carries one bound, so a parameter known to satisfy
    several gives one table per bound, the k-th table holding each
    parameter's k-th (or last) bound."""
    width = max((len(bs) for bs in scope.values()), default=0)
    tables: list[dict[str, NominalType]] = []
    for k in range(max(width, 1)):
        def nth(name: str) -> 'TpyType | None':
            bs = scope.get(name) or ()
            return bs[min(k, len(bs) - 1)] if bs else None
        out: dict[str, NominalType] = {}
        for name in scope:
            bound = nth(name)
            seen = {name}
            while isinstance(bound, TypeParamRef) and bound.name not in seen:
                seen.add(bound.name)
                bound = nth(bound.name)
            if isinstance(bound, NominalType):
                out[name] = bound
        tables.append(out)
    return tables


def _direct_fixed_int_binding(
        ptype: TpyType, arg_t: TpyType) -> tuple[str, TpyType] | None:
    """(type param, fixed-int type) when `arg_t` is a scalar fixed int bound
    straight to a bare type param -- the one binding the fixed-int join
    applies to. A param reached through a container, Optional or tuple is
    not direct: those are invariant, so a wider element never joins in."""
    while isinstance(ptype, (RefType, ReadonlyType, OwnType, SendType, SyncType)):
        ptype = ptype.wrapped
    if not isinstance(ptype, TypeParamRef):
        return None
    arg = unwrap_send_sync(arg_t)
    if isinstance(arg, OwnType):
        arg = arg.wrapped
    if not is_fixed_int_type(arg):
        return None
    return ptype.name, arg


class TypeOperations:
    """Type validation, substitution, and inference operations."""

    def __init__(self, ctx: SemanticContext):
        self.ctx = ctx
        # The last two exact constraints that disagreed on ownership, for the
        # refusal to name: the type parameter, the borrow and the owned
        # binding, and where each came from.
        self.last_disagreement: 'Disagreement | None' = None
        self._callable_slot: 'TpyType | None' = None
        # Where the exact constraint being matched sits: the parameter index
        # of the argument and its position in the callable's signature.
        self._match_param: 'int | None' = None
        self._callable_pos: 'str | None' = None
        # The soft position (`_agree_callable_readonly`): a type parameter
        # the slot spells as the whole of a parameter of a callable argument
        # whose signature adapts (a named function, an `Fn`, or any at an
        # `Fn` slot -- not an erased value at a `Callable` slot, whose
        # signature the fit takes exactly), the one contravariant position.
        # A type nested inside a parameter binds as spelled.
        self._soft_param = False
        # The expected type of a call's result is a hard source: its
        # callable's `readonly[X]` parameter binds as written.
        self._matching_expected = False
        # A still-pending generic receiver's method argument: a readonly
        # conformer member parameter binds as spelled
        # (`match_pending_receiver_arg`).
        self._hard_requirements = False
        self._exact_origins: 'dict[str, ConstraintOrigin]' = {}
        # The judge of defaults (`DefaultJudge`), whose query a generic
        # slot's default meets at its bound type; wired like `protocols`.
        self.default_judge: 'DefaultJudge'
        # Set after construction (ProtocolChecker depends on TypeOperations,
        # so it can't be constructed before us). Mirrors the deferred-wiring
        # pattern in TypeCompatibility. Used by validate_hashable_container_elem
        # for Hashable + Equatable conformance.
        self.protocols: ProtocolChecker
        # The argument receive a `__deref__` set is ranked with
        # (`call_ranking`); wired like `protocols`.
        self.compat: TypeCompatibility
        # How an undecided container argument meets one overload
        # candidate's parameter (`PendingNums.overload_leaves`), for the
        # overload matchers; wired like `protocols`.
        self.pending_arg_leaves: Callable[
            [TpyType, TpyType, bool],
            list[tuple[object | None, TpyType, TpyType]] | None] | None = None
        # Whether the cells a candidate's parameters want at those types
        # can hold them together (`PendingNums.wants_fit`).
        self.pending_wants_fit: Callable[
            [Mapping[int, TpyType]], dict[int, int] | None] | None = None
        # Types spelled before the layer's declarations are all registered,
        # whose bounds `drain_bound_checks` checks then; None once it ran.
        self._bound_checks: list[tuple[TpyType, SourceLocation | None,
                                       'BoundScope | None']] | None = []

    def resolve_type(self, typ: TpyType, *, protocols_only: bool = False) -> TpyType:
        """Sema-local type normalization.

        Runs on already-resolved `TpyType` values from the parser-side
        `TypeResolver` and applies the transformations that depend on
        sema state:

        - Bare `NominalType` matching a type parameter in the current
          function / record scope becomes `TypeParamRef` (parser emits
          `NominalType("T")` because type-param scope is scope-local
          to sema, not parser).
        - Structural wrappers (`PtrType`, `OwnType`, ...) recurse into
          their inner types so the transformation above reaches deeply
          nested positions.

        Args:
            protocols_only: If True, skip TypeParamRef conversion.
                Used during record registration when the type-parameter
                scope is not yet active.
        """
        if isinstance(typ, NominalType):
            if not protocols_only and not typ.type_args and not typ.is_protocol:
                func = self.ctx.func.current_function
                if isinstance(func, TpyFunction) and typ.name in func.type_params:
                    bound = func.type_param_bounds.get(typ.name)
                    return TypeParamRef(typ.name, bound=bound)
                if typ.name in (self.ctx.record_ctx.type_params or []):
                    return TypeParamRef(typ.name)
            if typ.type_args:
                new_args = tuple(
                    self.resolve_type(arg, protocols_only=protocols_only) if isinstance(arg, TpyType) else arg
                    for arg in typ.type_args
                )
                if any(new is not old for new, old in zip(new_args, typ.type_args)):
                    new_inner = tuple(a for a in new_args if isinstance(a, TpyType))
                    return typ.with_inner_types(new_inner)
            return typ
        if isinstance(typ, PtrType):
            resolved = self.resolve_type(typ.pointee, protocols_only=protocols_only)
            return PtrType(resolved, is_readonly=typ.is_readonly) if resolved is not typ.pointee else typ
        if isinstance(typ, (OwnType, ReadonlyType, AutoReadonlyType, AutoOwnType)):
            resolved = self.resolve_type(typ.wrapped, protocols_only=protocols_only)
            return type(typ)(resolved) if resolved is not typ.wrapped else typ
        if isinstance(typ, OptionalType):
            resolved = self.resolve_type(typ.inner, protocols_only=protocols_only)
            if resolved is typ.inner:
                return typ
            return typ.with_inner(resolved)
        if isinstance(typ, UnionType):
            resolved = tuple(self.resolve_type(m, protocols_only=protocols_only) for m in typ.members)
            return UnionType(resolved) if any(a is not b for a, b in zip(resolved, typ.members)) else typ
        if isinstance(typ, TupleType):
            resolved = tuple(self.resolve_type(e, protocols_only=protocols_only) for e in typ.element_types)
            return TupleType(resolved) if any(a is not b for a, b in zip(resolved, typ.element_types)) else typ
        return typ

    def _type_param_table(
        self, typ: NominalType,
    ) -> tuple[Sequence[TypeParamKind], Sequence[str], Mapping[str, TpyType]] | None:
        """The kinds, names and bounds of `typ`'s declared type parameters: a
        record's (user or stub-backed builtin) or a protocol's, else a
        factory builtin's TypeDef; None for a name none of them declares."""
        record_info = self.ctx.registry.get_record_for_type(typ)
        if record_info is not None:
            return (record_info.type_param_kinds, record_info.type_params,
                    record_info.type_param_bounds)
        if is_protocol_type(typ):
            protocol_info = protocol_info_of(typ)
            if protocol_info is None:
                return None
            kinds = (protocol_info.type_param_kinds
                     or [TypeParamKind.TYPE] * len(protocol_info.type_params))
            return kinds, protocol_info.type_params, protocol_info.type_param_bounds
        # Parser leaves some bare-name builtins without _module_qname (e.g.
        # `def f(x: list)`), so the simple-name scan is the factory fallback.
        qn = typ.qualified_name()
        td = get_type_def(qn) if qn else None
        if td is None or td.type_factory is None:
            td = find_factory_by_simple_name(typ.name)
        if td is not None and td.type_factory is not None:
            return td.param_kinds, td.param_names, {}
        return None

    def check_type_args(self, typ: TpyType, loc: SourceLocation | None, *,
                        bounds: bool) -> TpyType:
        """Refuse a type argument anywhere in `typ` that its generic does not
        accept: an integer for a type parameter or the reverse, an integer
        out of 0..2**64-1, and -- when `bounds` -- a type that breaks the
        parameter's declared bound. No position rule, so every place a type
        is written (annotation, alias body, base, bound) can apply it. The
        bound part needs every declaration's conformance facts, so before
        `drain_bound_checks` it is asked only through `queue_bound_check`.

        NOT pure: without `bounds`, every generic class `typ` names is
        formed there (`_note_class_formation`), so a caller that checks a
        type the program does not write would surface that class's copy
        verdicts.

        Returns `typ`."""
        if not bounds:
            self.note_class_formations(typ, loc)
        self._check_type_args(typ, loc, bounds=bounds)
        return typ

    def note_class_formations(self, typ: TpyType,
                              loc: SourceLocation | None, *,
                              open_only: bool = False) -> None:
        """Form every generic class `typ` names (`named_class_types`);
        `open_only` the ones at an open type parameter, which a generic
        body forwards."""
        for named in named_class_types(typ):
            if not open_only or contains_type_param(named):
                self._note_class_formation(named, loc)

    def _check_type_args(self, typ: TpyType, loc: SourceLocation | None, *,
                         bounds: bool) -> None:
        if isinstance(typ, NominalType) and typ.type_args:
            table = self._type_param_table(typ)
            if table is not None:
                kinds, names, declared = table
                _check_own_int_type_args(typ, kinds, names, loc)
                if len(typ.type_args) == len(kinds):
                    if is_protocol_type(typ):
                        # A record's and a factory's kinds are checked by
                        # their position rules.
                        for i, (arg, kind) in enumerate(zip(typ.type_args, kinds)):
                            check_type_arg_kind(typ, kind, names[i], arg, loc)
                    if bounds and declared:
                        subst = {n: a for n, a in zip(names, typ.type_args)
                                 if isinstance(a, TpyType)}
                        msg = type_param_bound_error(
                            subst, declared, typ.name, self.protocols)
                        if msg is not None:
                            raise SemanticError(msg, loc)
        for inner in typ.inner_types():
            self._check_type_args(inner, loc, bounds=bounds)

    def queue_bound_check(self, typ: TpyType, loc: SourceLocation | None,
                          scope: 'BoundScope | None' = None) -> None:
        """Check `typ`'s type arguments against their declared bounds: when
        `drain_bound_checks` runs, or after it once the records being
        registered are solved (`after_types`: a builder expansion's group).
        `scope` is the enclosing declaration's resolved bounds (a method's
        own over its class's), which a type parameter spelled in `typ`
        carries."""
        # A builder expansion's group checks its spellings when the group is
        # solved, with its names promoted, even before the layer's drain.
        if self._bound_checks is not None and self.ctx.late_group is None:
            self._bound_checks.append((typ, loc, scope))
            return
        if self.ctx.after_types_checks is None:
            self._check_bounds_in(typ, loc, scope)
            return
        # A group's records get their qualified names before its solve; the
        # deferred check reads the names as promoted then.
        registry = self.ctx.registry
        self.ctx.after_types(lambda: self._check_bounds_in(
            promote_bare_nominals(typ, registry), loc, scope))

    def _check_bounds_in(self, typ: TpyType, loc: SourceLocation | None,
                         scope: 'BoundScope | None') -> None:
        if not scope:
            self._check_type_args(typ, loc, bounds=True)
            return
        # A parameter holding several bounds satisfies a requirement any
        # one of them proves.
        first: SemanticError | None = None
        for table in protocol_bounds_in(scope):
            try:
                self._check_type_args(attach_type_param_bounds(typ, table),
                                      loc, bounds=True)
                return
            except SemanticError as err:
                first = first or err
        assert first is not None
        raise first

    def check_spelled_type(self, typ: TpyType, loc: SourceLocation | None,
                           scope: 'BoundScope | None' = None) -> TpyType:
        """`check_type_args` over a type a declaration spells, with its
        bound part through `queue_bound_check`. Returns the formed type,
        which the caller keeps (`check_type_args`)."""
        typ = self.check_type_args(typ, loc, bounds=False)
        self.queue_bound_check(typ, loc, scope)
        return typ

    def drain_bound_checks(self) -> None:
        """Check every queued type against its bounds, once every declaration
        of the analysis layer is registered; later spellings check at once."""
        queued, self._bound_checks = self._bound_checks, None
        for typ, loc, scope in queued or ():
            self._check_bounds_in(typ, loc, scope)

    def validate_type(
        self, typ: TpyType, allow_type_param_ref: bool = False, loc: SourceLocation | None = None,
        allow_forward_ref: bool = True, check_hashable_constraints: bool = True,
        allow_pointer_repr_dynamic: bool = False,
        bound_scope: 'BoundScope | None' = None,
        check_bounds: bool = True,
    ) -> TpyType:
        """Validate that a type is well-formed: its type arguments
        (`check_spelled_type`, the bound part read in `bound_scope` -- or
        skipped by `check_bounds` False, for a spelling already queued), then
        the position rules (`_validate_type`). Returns the formed type, which
        the caller keeps (`check_type_args`)."""
        if check_bounds:
            typ = self.check_spelled_type(typ, loc, bound_scope)
        else:
            typ = self.check_type_args(typ, loc, bounds=False)
        self._validate_type(
            typ, allow_type_param_ref, loc, allow_forward_ref=allow_forward_ref,
            check_hashable_constraints=check_hashable_constraints,
            allow_pointer_repr_dynamic=allow_pointer_repr_dynamic)
        return typ

    def _validate_type(
        self, typ: TpyType, allow_type_param_ref: bool = False, loc: SourceLocation | None = None,
        allow_forward_ref: bool = True, check_hashable_constraints: bool = True,
        allow_pointer_repr_dynamic: bool = False,
    ) -> None:
        """The position rules of `validate_type`.

        Args:
            typ: The type to validate.
            allow_type_param_ref: If True, TypeParamRef is allowed (for generic class definitions).
            loc: Optional source location for error messages.
            allow_forward_ref: If True, unknown NominalType records are allowed (for class registration).
            allow_pointer_repr_dynamic: If True, a top-level `Optional[@dynamic protocol]`
                is allowed -- it lowers to a `const P*` borrow, which is sound at a
                parameter position. Reset for any nested position (storage / container /
                Own slot), where the value-repr `std::optional<P>` of an abstract base is
                not representable.
        """
        # Closure-captured recurse helper: every internal recursive call uses
        # this so the four contextual params (`allow_type_param_ref`, `loc`,
        # `allow_forward_ref`, `check_hashable_constraints`) propagate
        # automatically into nested wrapper / container / tuple branches.
        # Manual kwarg-forwarding at each site was a recurring source of
        # flag-drop bugs (`Own[set[Forward]]` field false-rejecting because
        # the OwnType recursion reset `check_hashable_constraints=False`
        # back to the default True). The closure makes the drop structurally
        # impossible -- adding a new wrapper branch in the future cannot
        # forget to forward.
        def _recurse(inner: TpyType) -> None:
            # allow_pointer_repr_dynamic is deliberately NOT forwarded here: a
            # nested position -- container element, Own slot, tuple member -- is
            # storage-shaped, where Optional[@dynamic P] has no valid value-repr,
            # so it must stay rejected. The transparent readonly wrappers are the
            # exception and preserve the flag explicitly in their own branch.
            self._validate_type(
                inner, allow_type_param_ref, loc,
                allow_forward_ref=allow_forward_ref,
                check_hashable_constraints=check_hashable_constraints,
            )

        # `unsafe_interior_mutable[T]` is a reserved field marker that field
        # registration rejects, so reaching here means it was written on a
        # param, return, local, or container -- reject with a clear message
        # instead of letting the marker crash codegen.
        if isinstance(typ, InteriorMutableType):
            raise SemanticError(
                "unsafe_interior_mutable[...] is only valid on a class field declaration",
                loc)

        if isinstance(typ, TypeParamRef):
            if not allow_type_param_ref:
                raise SemanticError(f"Type parameter '{typ.name}' used outside of generic context", loc)
            if typ.kind == TypeParamKind.INT:
                raise int_type_param_as_type_error(typ.name, loc)
            return
        if isinstance(typ, NominalType) and typ.is_record:
            if typ.qualified_name() == "builtins.type":
                raise SemanticError("'type' cannot be used as a type annotation", loc)
            # Unified arity/validity check. See docs/ARCHITECTURE.md:
            # validity comes from qname/TypeDef/factory/record registry, not
            # from `_module_qname != None`. Prefer user-record info (may
            # shadow builtin names), then fall through to the factory
            # (covers bare-name NominalType like def f(x: list) that the
            # parser leaves without `_module_qname`).
            record_info = self.ctx.registry.get_record_for_type(typ)
            kinds: Sequence[TypeParamKind] | None = None
            if record_info is None:
                table = self._type_param_table(typ)
                if table is not None:
                    kinds = table[0]
            if record_info is not None:
                if typ.type_args:
                    if not record_info.is_generic():
                        raise SemanticError(f"Record '{typ.name}' is not generic, but type arguments were provided", loc)
                    if len(typ.type_args) != len(record_info.type_params):
                        raise SemanticError(
                            f"Record '{typ.name}' expects {len(record_info.type_params)} type arguments, "
                            f"got {len(typ.type_args)}",
                            loc,
                        )
                    self._validate_record_type_args(
                        typ, record_info, allow_type_param_ref, loc,
                        allow_forward_ref=allow_forward_ref,
                        check_hashable_constraints=check_hashable_constraints,
                    )
                elif record_info.is_generic():
                    raise SemanticError(
                        f"Generic record '{typ.name}' requires type arguments: "
                        f"{typ.name}[{', '.join(record_info.type_params)}]",
                        loc,
                    )
            elif kinds is not None:
                # Factory-only builtin: primitive singleton (empty kinds) or
                # generic container (list, dict, set, Array, Span, ...). Arity
                # mismatch -- including the bare-generic case -- is an error.
                if len(kinds) != len(typ.type_args):
                    if not typ.type_args and kinds:
                        raise SemanticError(
                            f"Generic type '{typ.name}' requires "
                            f"{len(kinds)} type argument{'s' if len(kinds) != 1 else ''}",
                            loc,
                        )
                    if typ.type_args and not kinds:
                        raise SemanticError(
                            f"Type '{typ.name}' is not generic, but type arguments were provided",
                            loc,
                        )
                    raise SemanticError(
                        f"Type '{typ.name}' expects {len(kinds)} type argument"
                        f"{'s' if len(kinds) != 1 else ''}, got {len(typ.type_args)}",
                        loc,
                    )
            elif self.ctx.registry.get_enum(typ.name) is not None:
                pass  # imported enum -- NominalType will be resolved to EnumType
            elif not allow_forward_ref:
                raise SemanticError(f"Unknown type: {typ.name}", loc)
            # Container element validation (containers are NominalType + TypeDef)
            elem_type = typ.get_element_type()
            if elem_type is not None:
                _recurse(elem_type)
                if is_protocol_type(elem_type):
                    raise SemanticError(
                        f"Protocol type '{elem_type}' cannot be used as a container element type",
                        loc,
                    )
            # Annotation-time gate for set/dict K. Deferred during early
            # record registration -- sibling records' methods aren't
            # populated yet, so we'd false-reject; validate_record_field_protocols
            # re-runs us post-registration with the default flag.
            if (is_set(typ) or is_dict(typ)) and check_hashable_constraints \
                    and not allow_type_param_ref:
                key_or_elem = typ.type_args[0] if typ.type_args else None
                if key_or_elem is not None and isinstance(key_or_elem, TpyType):
                    kind = "dict key" if is_dict(typ) else "set element"
                    # Reads the element's nocopy: a field annotation is
                    # checked once its module's records are solved.
                    self.ctx.after_types(
                        lambda elem=key_or_elem, kind=kind:
                        self.validate_hashable_container_elem(elem, kind, loc))
        elif isinstance(typ, OptionalType):
            _recurse(typ.inner)
            # Reject `Optional[Own[Polymorphic]]`: a polymorphic Own lowers to
            # `unique_ptr<P>` (P abstract / a @dynamic protocol), so the
            # Optional slot is `optional<unique_ptr<P>>` -- a double indirection
            # the member-access, call-site, and isinstance lowerings do not
            # thread (a concrete Own collapses to `optional<P>` by value and
            # stays supported). Point users at `Optional[Box[P]]`, the
            # idiomatic nullable owned-polymorphic form. Mirrors the
            # `Own[Optional[Polymorphic]]` rejection in the OwnType branch.
            own_inner = unwrap_readonly(typ.inner)
            if isinstance(own_inner, OwnType):
                own_pointee = unwrap_readonly(own_inner.wrapped)
                if (isinstance(own_pointee, NominalType)
                        and (is_polymorphic_class_type(own_pointee, self.ctx.registry)
                             or is_dynamic_dispatch_inner(own_pointee, self.ctx.registry))):
                    raise SemanticError(
                        f"`Optional[Own[{own_pointee.name}]]` is not yet "
                        f"supported: a polymorphic `Own[{own_pointee.name}]` "
                        f"is already held through one indirection, so the "
                        f"optional slot is a double indirection that member "
                        f"access and isinstance do not thread today. Use "
                        f"`Optional[Box[{own_pointee.name}]]` for a nullable "
                        f"owned polymorphic value instead.",
                        loc,
                    )
            if is_protocol_type(typ.inner) and not allow_pointer_repr_dynamic:
                proto_def = protocol_info_of(typ.inner)
                if proto_def and proto_def.is_dynamic:
                    raise SemanticError(
                        f"Optional[{typ.inner}] is only supported at a parameter "
                        f"position (where it lowers to a `const {typ.inner}*` "
                        f"borrow). In a field, return, local, container, or owned "
                        f"slot it has no value representation; use `Optional"
                        f"[Box[{typ.inner}]]` for owned storage or a separate "
                        f"'has' flag instead",
                        loc,
                    )
        elif isinstance(typ, UnionType):
            non_none = [m for m in typ.members if not is_void_like_type(m)]
            protocols = [m for m in non_none if is_protocol_type(m)]
            concrete = [m for m in non_none if not is_protocol_type(m)]
            if protocols and concrete:
                proto_names = ", ".join(f"'{m}'" for m in protocols)
                raise SemanticError(
                    f"Cannot mix protocol types ({proto_names}) with concrete types in a union",
                    loc,
                )
            if protocols:
                for p in protocols:
                    proto_def = protocol_info_of(p)
                    if proto_def and proto_def.is_dynamic:
                        raise SemanticError(
                            f"@dynamic protocol '{p}' cannot be used in a protocol union; "
                            f"only static protocols are supported",
                            loc,
                        )
            for member in typ.members:
                _recurse(member)
        elif isinstance(typ, RefType):
            # Ref-wrapped param/return types -- recurse into the underlying
            # type. Without this branch, validate_type silently bottoms out
            # at the `get_element_type()` fallback (Ref forwards element
            # extraction to the wrapped, which returns None for class /
            # Own / Optional / etc.), bypassing all checks on method params.
            _recurse(typ.wrapped)
        elif isinstance(typ, TupleType):
            # Recurse element-wise. Without this branch, tuple element types
            # (e.g. `Own[Optional[Polymorphic]]` nested in `tuple[..., ...]`)
            # bypass every recursive rejection in this function, because
            # `TupleType.get_element_type()` returns None and the
            # `NominalType` container-element fallback at the tail of
            # this elif chain never fires for tuples.
            for member in typ.element_types:
                _recurse(member)
        elif isinstance(typ, OwnType):
            _recurse(typ.wrapped)
            # Reject `Own[Optional[Polymorphic]]`: an Own-Optional slot of
            # a polymorphic class is laid out for the base only, so a
            # derived value stored into it would slice, and isinstance
            # dispatch has no valid pointer lowering. `is_polymorphic_class_type`
            # returns False for unregistered records (forward-ref case),
            # so this gate naturally defers to the post-registration
            # revalidation pass like the Optional[@dynamic] check above.
            opt = unwrap_readonly(typ.wrapped)
            if isinstance(opt, OptionalType):
                opt_inner = unwrap_readonly(opt.inner)
            else:
                opt_inner = None
            if (isinstance(opt, OptionalType)
                    and isinstance(opt_inner, NominalType)
                    and is_polymorphic_class_type(opt_inner, self.ctx.registry)):
                cls = opt_inner.name
                raise SemanticError(
                    f"`Own[Optional[{cls}]]` is not yet supported: an "
                    f"Own-Optional slot of a polymorphic class is laid "
                    f"out for `{cls}` only, so storing a derived class "
                    f"into it would slice the dynamic type and isinstance "
                    f"dispatch on the slot has no valid lowering today. "
                    f"Use `Optional[{cls}]` (borrowed pointer that may "
                    f"be None) or `Box[{cls}]` (owned, polymorphism-"
                    f"preserving) instead.",
                    loc,
                )
        elif isinstance(typ, (ReadonlyType, AutoReadonlyType)):
            # readonly is a transparent same-position wrapper, so preserve
            # allow_pointer_repr_dynamic across it: readonly[Optional[@dynamic P]]
            # at a parameter is still a pointer-repr borrow (const P*), unlike
            # the container/Own/tuple positions where _recurse resets the flag.
            self._validate_type(
                typ.wrapped, allow_type_param_ref, loc,
                allow_forward_ref=allow_forward_ref,
                check_hashable_constraints=check_hashable_constraints,
                allow_pointer_repr_dynamic=allow_pointer_repr_dynamic,
            )
        elif isinstance(typ, AutoOwnType):
            # auto_own[T] is stripped before sema body analysis, but
            # registration may still call validate_type on a freshly-parsed
            # return type before the strip pass runs. Mirror the AutoReadonly
            # branch so any pre-strip residue is still validated.
            _recurse(typ.wrapped)
        elif isinstance(typ, (FinalType, ClassVarType)):
            # `Final[T]` / `ClassVar[T]` annotations. These are stripped
            # during sema body analysis, but variable type annotations are
            # validated BEFORE the strip (see `statements.py::_analyze_var_decl`),
            # so an unrecognized `Final[Unknown]` would otherwise fall
            # through to the tail `get_element_type` fallback as a no-op.
            _recurse(typ.wrapped)
        elif isinstance(typ, PtrType):
            _recurse(typ.pointee)
            if is_protocol_type(typ.pointee):
                # Only static protocols are rejected. @dynamic protocols
                # carry a runtime vtable, so `Ptr[P]` for @dynamic P is a
                # well-defined non-owning protocol reference. If
                # protocol_info_of is None here, the protocol isn't yet
                # registered (record fields validate before protocols);
                # defer to validate_record_field_protocols' re-pass,
                # which runs post-registration and re-fires this check.
                proto_def = protocol_info_of(typ.pointee)
                if proto_def is not None and not proto_def.is_dynamic:
                    raise SemanticError(
                        f"Static protocol type '{typ.pointee}' cannot be used as a pointer element type "
                        f"(only @dynamic protocols, which carry a runtime vtable, can)",
                        loc,
                    )
        elif (elem_type := typ.get_element_type()) is not None:
            _recurse(elem_type)
            if is_protocol_type(elem_type):
                raise SemanticError(
                    f"Protocol type '{elem_type}' cannot be used as a container element type",
                    loc,
                )

    def validate_hashable_container_elem(
        self, elem: TpyType, kind: Literal["set element", "dict key"],
        loc: SourceLocation | None,
    ) -> None:
        """Validate that `elem` can be used as a set element / dict key.

        `kind` is "set element" or "dict key" and feeds into diagnostics.
        Hash-table-backed ordered_set / ordered_map store entries in
        `std::pair<const K, ...>`, which requires copy-constructible K;
        @nocopy types are rejected first with a precise message so the
        user doesn't hit a wall of C++ template errors from container
        internals. Hashability is the second gate: a non-hashable K
        otherwise fails C++ build with `static_assert(__is_invocable<
        const _Hash&, const _Key&>{})`.

        Called both from annotation-time validation (validate_type, above)
        and from literal/comprehension expression analysis (4 callers in
        sema/expressions.py).
        """
        if isinstance(elem, OwnType):
            elem = elem.wrapped
        if isinstance(elem, IntLiteralType):
            return
        # A leaf whose cell decides it is a number of its family whatever
        # width it takes: asked as one.
        elem = leaves_as_numbers(elem)
        if is_enum_type(elem):
            return
        if isinstance(elem, PendingViewType):
            return
        if self.ctx.is_type_non_copyable(elem):
            raise SemanticError(nocopy_container_elem_error(elem, kind), loc)
        # Need BOTH Hashable AND Equatable -- ordered_set/ordered_map use
        # std::hash (requires __hash__) and std::equal_to (requires __eq__).
        # Conformance walks the inheritance chain, so `class Child(Base)`
        # where Base defines either dunder is accepted via Base.
        hashable_ok = self.protocols.type_conforms_to_protocol(elem, _HASHABLE)
        equatable_ok = self.protocols.type_conforms_to_protocol(elem, _EQUATABLE)
        if hashable_ok and equatable_ok:
            return
        # User-record specific guidance: tell the user exactly which dunder
        # is missing instead of the generic "not hashable" message.
        if isinstance(elem, NominalType) and elem.is_user_record:
            missing = []
            if not hashable_ok:
                missing.append("__hash__")
            if not equatable_ok:
                missing.append("__eq__")
            missing_str = " and ".join(missing)
            pronoun = "them" if len(missing) > 1 else "it"
            raise SemanticError(
                f"Type '{elem}' cannot be used as a {kind} "
                f"(missing {missing_str}; "
                f"use @dataclass(frozen=True) or define {pronoun} explicitly)",
                loc,
            )
        raise SemanticError(
            f"Type '{elem}' cannot be used as a {kind} (not hashable)", loc,
        )

    def validate_record_type_args(
        self, typ: NominalType, record_info: RecordInfo, allow_type_param_ref: bool = False,
        loc: SourceLocation | None = None,
        allow_forward_ref: bool = True, check_hashable_constraints: bool = True,
    ) -> NominalType:
        """`_validate_record_type_args` after the type argument kind and
        range check over the whole of `typ`. Returns the formed type, which
        the caller keeps (`check_type_args`)."""
        formed = self.check_type_args(typ, loc, bounds=False)
        assert isinstance(formed, NominalType)
        self._validate_record_type_args(
            formed, record_info, allow_type_param_ref, loc,
            allow_forward_ref=allow_forward_ref,
            check_hashable_constraints=check_hashable_constraints)
        return formed

    def _validate_record_type_args(
        self, typ: NominalType, record_info: RecordInfo, allow_type_param_ref: bool = False,
        loc: SourceLocation | None = None,
        allow_forward_ref: bool = True, check_hashable_constraints: bool = True,
    ) -> None:
        """Validate that type arguments match their expected kinds (TYPE vs INT).

        Args:
            typ: The NominalType with type_args to validate.
            record_info: The RecordInfo with type_param_kinds.
            allow_type_param_ref: If True, allow TypeParamRef as valid types.
            loc: Optional source location for error messages.
            allow_forward_ref / check_hashable_constraints: forwarded to the
                recursive `validate_type` calls so wrapper-form type args
                (`MyGeneric[set[Forward]]`) honor the outer caller's deferral.
        """
        # Same closure pattern as `validate_type` -- one binding so flag
        # forwarding can't drift across the two recursive type-arg sites.
        def _recurse(inner: TpyType) -> None:
            self._validate_type(
                inner, allow_type_param_ref, loc,
                allow_forward_ref=allow_forward_ref,
                check_hashable_constraints=check_hashable_constraints,
            )

        if not record_info.type_param_kinds:
            # Legacy: no kinds specified, assume all TYPE
            for arg in typ.type_args:
                if isinstance(arg, TpyType):
                    _recurse(arg)
                else:
                    raise SemanticError(
                        f"Record '{typ.name}' does not accept integer type arguments",
                        loc,
                    )
            return

        for i, (arg, kind) in enumerate(zip(typ.type_args, record_info.type_param_kinds)):
            check_type_arg_kind(typ, kind, record_info.type_params[i], arg, loc)
            if kind == TypeParamKind.TYPE:
                _recurse(arg)
        self._check_field_defaults_at(typ, record_info, loc)

    def _check_field_defaults_at(self, typ: NominalType,
                                 record_info: RecordInfo,
                                 loc: SourceLocation | None) -> None:
        """A generic class's field default judged at its type parameter
        (`class Box[T]: x: T = 200`) takes the field's type at the
        arguments `typ` forms it with, as the same value written in a
        concrete twin's field (`DefaultJudge.check_at`), refused where the
        type is formed. A type formed before the default is judged is
        checked once it is (`check_pending_default_forms`)."""
        if contains_type_param(typ):
            return
        subst: dict[str, TpyType | int] | None = None
        for fld in record_info.fields:
            default = fld.default_expr
            if default is None or not contains_type_param(fld.type):
                continue
            if judged_of(default) is None:
                self.ctx.pending_default_forms.append((typ, record_info, loc))
                return
            if subst is None:
                subst = self.record_subst(typ, record_info)
            formed = self.substitute_type_params(fld.type, subst)
            what = f"field '{fld.name}' of '{typ}'"
            try:
                self.default_judge.check_at(
                    default, formed, what,
                    unheld=f"Default field value of {what} must be a "
                    f"constant its type holds")
            except SemanticError as e:
                raise SemanticError(e.message, loc) from None

    def check_pending_default_forms(self) -> None:
        """Check the generic class types formed before their field
        defaults were judged (`_check_field_defaults_at`)."""
        pending, self.ctx.pending_default_forms = (
            self.ctx.pending_default_forms, [])
        for typ, record_info, loc in pending:
            self._check_field_defaults_at(typ, record_info, loc)

    def substitute_call_result(self, typ: TpyType,
                               subst: dict[str, TpyType | int]) -> TpyType:
        """A callee's declared return substituted at a call. What a call
        produces never holds an owned borrow, so an `Own[T]` at a T bound to
        one (`Own[Ref[X]]`) is `Own[X]`; a parameter keeps the marker, which
        the copy check reads."""
        return call_result_form(self.substitute_type_params(typ, subst))

    def callee_result(self, fi: FunctionInfo,
                      subst: dict[str, TpyType | int]) -> TpyType:
        """What a call to `fi` at `subst` returns (`substitute_call_result`).
        A coroutine's `Cancellable` is formed at its declared result
        substituted, not at the bare awaited `T`: `-> Own[T]` at
        `T := readonly[C]` hands out an owned `C`."""
        if fi.async_inner_return is not None:
            result = self.substitute_call_result(fi.async_inner_return, subst)
            # `-> None` awaits to None: the type argument position's None.
            return make_cancellable(
                NONE if isinstance(result, VoidType) else result)
        return self.substitute_call_result(fi.return_type, subst)

    def field_type_at(self, field_type: TpyType,
                      subst: dict[str, TpyType | int]) -> TpyType:
        """A field declared `field_type` as a receiver at `subst` reads it:
        substituted, in its storage form -- a field `v: T` at `T = Own[P]`
        holds a `P`, as the hand-written twin's `v: P` (a `readonly[T]`
        field a `readonly[P]`). The one rule every field read applies."""
        # The storage form is taken before `canonical_readonly`, which
        # reads `readonly[Own[X]]` as the caller's own `Own[X]` (a result).
        if not subst:
            return field_type
        # A parameter the receiver's arguments do not bind (a base's field
        # read at the subclass's arguments) stays as written.
        unbound = {n: r for n, r in inner_type_param_refs(field_type).items()
                   if n not in subst}
        t = self._substitute(field_type, {**unbound, **subst})
        if isinstance(t, ReadonlyType) and isinstance(t.wrapped, OwnType):
            t = ReadonlyType(unowned(t.wrapped))
        elif isinstance(t, OwnType):
            t = unowned(t)
        return canonical_readonly(t)

    def field_type_of(self, field_type: TpyType, owner: NominalType,
                      info: 'RecordInfo | ProtocolInfo') -> TpyType:
        """A field `info` declares, read at `owner`, the type that
        declares it as some asker restates it (`field_type_at` at the
        owner's arguments, INT-kind ones included)."""
        return self.field_type_at(field_type, self.record_subst(owner, info))

    def substitute_type_params(self, typ: TpyType, subst: dict[str, TpyType | int]) -> TpyType:
        """Substitute type parameters with concrete types.

        Args:
            typ: The type containing potential TypeParamRef instances.
            subst: Mapping from type parameter names to concrete types or integers.

        Returns:
            The type with all TypeParamRef instances replaced by their concrete types.
        """
        return canonical_readonly(self._substitute(typ, subst))

    def _substitute(self, typ: TpyType, subst: dict[str, TpyType | int]) -> TpyType:
        # Keeps every readonly: only the value positions `canonical_readonly`
        # settles may drop one -- a handle's referent (`Ptr[readonly[T]]` at
        # `T = int32`) is const storage, not a copy.
        # PERF TODO: candidate for memoization by (typ, frozen(subst)) if profile
        # shows this is hot. Frozen dataclass types are hashable. Needs profiling
        # data post-mypyc before acting; not a top hotspot in current profiles.
        collapsed = _collapse_readonly_arg(
            typ, lambda t: self._substitute(t, subst))
        if collapsed is not None:
            return collapsed
        if isinstance(typ, TypeParamRef):
            if typ.name in subst:
                replacement = subst[typ.name]
                if isinstance(replacement, int):
                    # INT type params: keep as TypeParamRef for expression contexts (codegen uses the name)
                    # Type-level substitution for Array etc. is handled below
                    return typ
                return typ.substituted(replacement)
            raise SemanticError(f"Unknown type parameter '{typ.name}'")
        # Special handling for Array: substitute size if it's a TypeParamRef
        if is_array(typ):
            elem, size = typ.type_args[0], typ.type_args[1]
            new_elem = self._substitute(elem, subst)
            new_size = size
            if isinstance(size, TypeParamRef) and size.name in subst:
                new_size = subst[size.name]
            if new_elem != elem or new_size != size:
                return make_array(new_elem, new_size)
            return typ
        # NominalType (user records and module-defined generics like
        # UninitArrayStorage[T, N]) can have mixed TpyType/int type_args.
        # map_inner_types operates on TpyType -> TpyType, so it can't
        # substitute int-valued TypeParamRefs.  Same reason as Array above
        # needs direct handling.  Exact type check avoids catching NominalType
        # subclasses which don't have int args.
        if type(typ) is NominalType and typ.type_args:
            new_args: list[TpyType | int] = []
            changed = False
            for arg in typ.type_args:
                if isinstance(arg, TypeParamRef) and arg.name in subst:
                    repl = subst[arg.name]
                    new_args.append(typ.substituted_arg(arg, arg.substituted(repl))
                                    if isinstance(repl, TpyType) else repl)
                    changed = True
                elif isinstance(arg, TpyType):
                    new_arg = self._substitute(arg, subst)
                    new_args.append(new_arg)
                    if new_arg is not arg:
                        changed = True
                else:
                    new_args.append(arg)  # already-concrete int value
            if changed:
                return NominalType(typ.name, tuple(new_args), typ.is_protocol,
                                 typ._module_qname, typ.is_dynamic_protocol)
            return typ
        result = substitute_inner_types(typ, lambda t: self._substitute(t, subst))
        # A pointee is a bare-T slot: a Ref bound from inference must not
        # nest as Ptr[Ref[T]] (see to_bare_slot_form).
        if isinstance(result, PtrType) and isinstance(result.pointee, RefType):
            result = PtrType(to_bare_slot_form(result.pointee), result.is_readonly)
        return result

    def build_type_substitution(self, record_type: TpyType
                                ) -> dict[str, TpyType | int]:
        """Build a type parameter substitution map for a generic record instantiation.

        Works for all types: user records and module types (NominalType) use
        RecordInfo.type_params + type_args; non-NominalType builtins (
        etc.) use extract_type_params from the module system.

        Returns:
            Mapping from type parameter names to concrete types or integers.
            For example: {"T": int32, "N": 8} for Matrix[int32, 8].
        """
        if isinstance(record_type, NominalType):
            record_info = self.ctx.registry.get_record_for_type(record_type)
            if not record_info or not record_info.is_generic():
                return {}
            return self.record_subst(record_type, record_info)
        return builtin_modules.extract_type_params(record_type)

    @staticmethod
    def record_subst(record_type: NominalType, record_info: RecordInfo
                      ) -> dict[str, TpyType | int]:
        if not record_type.type_args:
            return {}
        subst = dict(zip(record_info.type_params, record_type.type_args))
        if native_storage_arg(type_def_of(record_type)):
            # An open `T` argument is its storage form; a written
            # `SpanIter[Own[Cell]]` keeps what it says.
            subst = {k: unowned(v) if isinstance(v, TypeParamRef) else v
                     for k, v in subst.items()}
        return subst

    def _note_class_formation(self, typ: NominalType,
                              loc: SourceLocation | None) -> None:
        """A written class type at type arguments forms that instantiation
        of the class -- an annotation, a base, a constructor's or an
        alias's spelling alike -- so its members' owning-slot copy
        obligations are answered there (`sema/own_copy.py`), by a check
        that commits: a query names the type without forming it. A
        construction is the other formation (`calls.py`)."""
        if not self.ctx.slot_step_commits():
            return
        record_info = self.ctx.registry.get_record_for_type(typ)
        if (record_info is None or not record_info.is_generic()
                or len(typ.type_args) != len(record_info.type_params)):
            return
        self.ctx.record_own_copy_instantiation(
            record_info, self.record_subst(typ, record_info),
            is_record=True, at=loc)

    def substitute_types(self, typ: TpyType, subst: dict[str, TpyType]) -> TpyType:
        """Recursively substitute types throughout a type structure.

        Substitutes SelfType and TypeParamRef according to the substitution map.
        Handles nested types like Own[Self], Ptr[T], list[T], etc.
        Uses map_inner_types for generic traversal of wrapper types. The
        result is settled (`settled_substitution`).
        """
        return settled_substitution(typ, substitute_types_unsettled(typ, subst))

    def substitute_self(self, typ: TpyType, actual: TpyType) -> TpyType:
        """Recursively substitute SelfType with actual type throughout a type structure.

        Handles nested types like Own[Self], Ptr[Self], list[Self], etc.
        Uses map_inner_types for generic traversal of wrapper types.
        """
        return substitute_self(typ, actual)

    def is_forwarded_type_param(self, typ: TpyType, type_params: list[str]) -> bool:
        """Check if a type references one of the given type parameters.

        At parse time, type parameters in base class type args appear as NominalType
        (e.g., Container[T] has T as NominalType("T"), not TypeParamRef("T")).
        This function checks for both forms.
        """
        if isinstance(typ, TypeParamRef):
            return typ.name in type_params
        if isinstance(typ, NominalType):
            # A NominalType with no type_args and name matching a type param is a forwarded param
            if not typ.type_args and typ.name in type_params:
                return True
            # Also check nested type args (e.g., Container[list[T]] or Parent[Sequence[T]])
            for type_arg in typ.type_args:
                if isinstance(type_arg, TpyType) and self.is_forwarded_type_param(type_arg, type_params):
                    return True
        if isinstance(typ, PtrType):
            return self.is_forwarded_type_param(typ.pointee, type_params)
        if isinstance(typ, OwnType):
            return self.is_forwarded_type_param(typ.wrapped, type_params)
        if isinstance(typ, ReadonlyType):
            return self.is_forwarded_type_param(typ.wrapped, type_params)
        return False

    def get_type_param_bound(self, ref: TypeParamRef) -> TpyType | None:
        """The declared bound of type parameter `ref`, or None when it has
        none: the bound its declaration attached to the ref."""
        if ref.bound is not None:
            return ref.bound
        return self.ctx.type_param_bound(ref.name)

    def bound_chain(self, ref: TypeParamRef) -> 'Iterator[TpyType]':
        """The bounds a `U: T` chain reaches from `ref`, nearest first: each
        type parameter's immediate bound, followed while it names another
        type parameter. Ends at a missing bound or a cycle (`U: V, V: U`),
        so a walk that finds no answer in it answers no."""
        seen: set[str] = set()
        cur: TpyType = ref
        while isinstance(cur, TypeParamRef) and cur.name not in seen:
            seen.add(cur.name)
            bound = self.get_type_param_bound(cur)
            if bound is None:
                return
            yield bound
            cur = bound

    def chain_bound(self, ref: TypeParamRef) -> TpyType | None:
        """The bound `ref`'s `U: T` chain ends at, or None when it ends at a
        missing bound or a cycle (`bound_chain`)."""
        bound: TpyType | None = None
        for bound in self.bound_chain(ref):
            pass
        return None if isinstance(bound, TypeParamRef) else bound

    def is_reference_type_param(self, typ: TpyType) -> bool:
        """Whether `typ` is an open TYPE parameter whose bound guarantees an
        object at every instantiation (`ReferenceType` conformance)."""
        return (isinstance(typ, TypeParamRef)
                and self.protocols.satisfies_bound(typ, REFERENCE_TYPE_PROTOCOL))

    def is_value_type_param(self, typ: TpyType) -> bool:
        """Whether `typ` is an open TYPE parameter bounded `ValueType`: a
        value at every instantiation. The bound on the ref answers it; a
        body-written ref carries none yet, so the declaration in scope
        does."""
        return (isinstance(typ, TypeParamRef)
                and is_value_type_bound(self.get_type_param_bound(typ)))

    def _exact_takes_subclass(self, a: TpyType, b: TpyType) -> TpyType | None:
        """Of an exact constraint (a callable's declared `Base` parameter)
        and a neutral one naming a subclass of it (a `Child` argument), the
        subclass: the callable receives it as its `Base` parameter (the
        upcast the callable fit warns). None for any other pair."""
        for exact, neutral in ((a, b), (b, a)):
            if (isinstance(exact, ExactBorrow)
                    and _constraint_core(neutral)[1] == "neutral"):
                sub = unwrap_ref_type(neutral)
                if (isinstance(sub, NominalType)
                        and isinstance(exact.wrapped, NominalType)
                        and self.inherits_in_cpp(sub, exact.wrapped)):
                    return neutral
        return None

    def _agree_callable_readonly(
        self, name: str, existing: TpyType, entry: TpyType, soft: bool,
        inferred: InferenceBindings,
    ) -> tuple[TpyType, TpyType]:
        """`existing` and `entry`, the two constraints on type parameter
        `name`, ready for the ordinary merge. A constraint a callable
        argument's readonly parameter gave is soft (`entry` when `soft`,
        `existing` per `InferenceBindings.callable_readonly`): that callable
        takes the plain value as well (contravariance), so it constrains as
        its core `X` (`match_type_with_inference` strips it) and agrees with
        a hard constraint (an argument, the expected type, an explicit type
        argument) naming `X` or `readonly[X]`, which decides the binding.
        `min(ps, key=area)` with `area` taking `readonly[P]` binds `T = P`,
        `run(area, ro_p)` binds `T = readonly[P]`."""
        weak = inferred.callable_readonly
        was_soft = name in weak
        if soft == was_soft:
            return existing, entry
        e_core = _constraint_core(existing)[0]
        n_core = _constraint_core(entry)[0]
        if unwrap_readonly(e_core) != unwrap_readonly(n_core):
            if was_soft:
                weak.discard(name)
            return existing, entry
        if was_soft:
            weak.discard(name)
            return _with_constraint_core(existing, n_core), entry
        return existing, _with_constraint_core(entry, e_core)

    def match_expected_with_inference(
        self, pattern: TpyType, expected: TpyType,
        inferred: InferenceBindings,
    ) -> bool:
        """`match_type_with_inference` of a call's result `pattern` against
        the type its context expects: a hard source, so a `readonly[X]`
        parameter of an expected callable binds `readonly[X]`."""
        outer = self._matching_expected
        self._matching_expected = True
        try:
            return self.match_type_with_inference(pattern, expected, inferred)
        finally:
            self._matching_expected = outer

    def match_pending_receiver_arg(
        self, pattern: TpyType, arg: TpyType,
        inferred: InferenceBindings,
    ) -> bool:
        """`match_type_with_inference` of a method parameter of a generic
        receiver whose type arguments are still open: a protocol
        argument's readonly member binds `T` hard, as the receiver keeps
        what this one call commits
        (BUGS.md#pending-receiver-readonly-member-binds-as-spelled)."""
        outer = self._hard_requirements
        self._hard_requirements = True
        try:
            return self.match_type_with_inference(pattern, arg, inferred)
        finally:
            self._hard_requirements = outer

    def match_type_with_inference(
        self,
        param_type: TpyType,
        arg_type: TpyType,
        inferred: dict[str, TpyType],
        exact: bool = False,
    ) -> bool:
        """Match param_type against arg_type, collecting type param inferences.

        Returns True if types match (with inference), False otherwise.

        A position constrains a type parameter `exact`ly (a callable
        argument's declared parameter types and return, a user class's type
        argument: `Own` kept) or neutrally (an argument value at `x: T`, an
        iterator step, an element of a container owning its elements: agrees
        with `X` and `Own[X]` alike). The kind rides in the entry until
        `settle_inferred`: an exact borrow is `Ref[X]`, an exact owned value
        `Own[X]`, a neutral binding bare `X`.
        """
        # Send/Sync markers are sema-only slot assertions enforced at the
        # compatibility check, not here -- peel both sides so a marker never
        # blocks a match or binds into an inferred type param.
        if isinstance(param_type, (SendType, SyncType)):
            param_type = unwrap_send_sync(param_type)
        if isinstance(arg_type, (SendType, SyncType)):
            arg_type = unwrap_send_sync(arg_type)

        # RefType wrapper on param: strip Ref from param side and also strip
        # from arg if present (Ref[T] param accepts both T and Ref[T] args).
        if isinstance(param_type, RefType):
            return self.match_type_with_inference(param_type.wrapped, unwrap_ref_type(arg_type), inferred, exact)
        # Ref on arg side is preserved for type param inference -- this lets
        # map(identity, pts) infer U=Ref[Point] from identity's return type,
        # so the template emits val_or_ref<Point> for reference preservation.

        # ReadonlyType wrapper: unwrap for matching (readonly[T] accepts T and readonly[T])
        if isinstance(param_type, ReadonlyType):
            # An owned readonly value (`Own[readonly[V] | None]`) is matched
            # by what it holds, its ownership kept.
            arg_unwrapped = (OwnType(unwrap_readonly(arg_type.wrapped))
                             if isinstance(arg_type, OwnType)
                             else unwrap_readonly(arg_type))
            # A protocol is conformed to through the argument's access
            # (`protocol_type_args_of`): a readonly source lends its
            # elements readonly.
            if (is_protocol_type(param_type.wrapped)
                    and not isinstance(arg_type, OwnType)):
                arg_unwrapped = arg_type
            return self.match_type_with_inference(param_type.wrapped, arg_unwrapped, inferred, exact)

        # Own[T] wrapper on argument -- unwrap before matching.
        # Own is an ownership marker (e.g. from copy()), not a distinct type.
        # Remember it was explicitly owned: an Own[T] param binding such an arg
        # may strip an incidental inner borrow (see the Own[T] param branch).
        arg_was_owned = isinstance(arg_type, OwnType)
        if isinstance(arg_type, OwnType):
            arg_type = arg_type.wrapped
        # A list literal's storage is still open: its own arms below.
        arg_type = bound_as_spelled(arg_type, lists=False)

        # TypeParamRef -- infer or check consistency
        if isinstance(param_type, TypeParamRef):
            if not solves(inferred, param_type.name):
                bare = unwrap_readonly(unwrap_ref_type(arg_type))
                return (isinstance(bare, TypeParamRef)
                        and bare.name == param_type.name)
            arg_type = _constraint_entry(arg_type, arg_was_owned, exact)
            soft = (self._soft_param
                    and isinstance(_constraint_core(arg_type)[0], ReadonlyType))
            if exact and self._callable_pos is not None:
                self._exact_origins.setdefault(
                    param_type.name,
                    ConstraintOrigin(self._match_param, self._callable_pos,
                                     self._callable_slot))
            # UnknownElementType is a "no info" placeholder from an empty
            # container literal. Either side can be it; the concrete side
            # wins, a soft one staying soft, so `f([1], [])` and `f([], [1])`
            # infer T identically.
            if isinstance(arg_type, UnknownElementType) and (
                    param_type.name in inferred):
                return True
            if isinstance(inferred.get(param_type.name), UnknownElementType):
                del inferred[param_type.name]
            if soft:
                arg_type = _with_constraint_core(
                    arg_type, unwrap_readonly(_constraint_core(arg_type)[0]))
            if param_type.name in inferred:
                existing, arg_type = self._agree_callable_readonly(
                    param_type.name, inferred[param_type.name], arg_type,
                    soft, inferred)
                merged = _merge_constraint_kinds(existing, arg_type)
                if merged is not None:
                    if merged is _DISAGREE:
                        here = ConstraintOrigin(self._match_param,
                                                self._callable_pos,
                                                self._callable_slot)
                        before = self._exact_origins.get(param_type.name,
                                                         ConstraintOrigin())
                        if isinstance(arg_type, OwnType):
                            lent, owned = existing, arg_type
                            lent_at, owned_at = before, here
                        else:
                            lent, owned = arg_type, existing
                            lent_at, owned_at = here, before
                        self.last_disagreement = Disagreement(
                            param_type.name, _constraint_core(lent)[0],
                            owned, lent_at, owned_at)
                        return False
                    inferred[param_type.name] = merged
                    return True
                upcast = self._exact_takes_subclass(existing, arg_type)
                if upcast is not None:
                    inferred[param_type.name] = upcast
                    return True
                if isinstance(existing, IntLiteralType) and is_integer_type(arg_type):
                    inferred[param_type.name] = arg_type
                    return True
                if isinstance(existing, FloatLiteralType) and is_float_type(arg_type):
                    inferred[param_type.name] = arg_type
                    return True
                # Ref[T] matches bare T: the same type param can be inferred
                # as bare T (from iterables) and Ref[T] (from function returns).
                # The bare one wins whichever comes first, so the verdict
                # does not depend on argument order.
                if isinstance(arg_type, RefType) and arg_type.wrapped == existing:
                    return True
                if isinstance(existing, RefType) and existing.wrapped == arg_type:
                    inferred[param_type.name] = arg_type
                    return True
                return self.types_match_for_inference(existing, arg_type)
            inferred[param_type.name] = arg_type
            if soft:
                inferred.callable_readonly.add(param_type.name)
            return True

        # Protocol with TypeParamRef in type_args (e.g., NativeIterable[T],
        # NativeIterable[tuple[K, V]]) -- TypeParamRefs may be nested
        if is_protocol_type(param_type) and param_type.type_args:
            if any(isinstance(t, TpyType) and contains_type_param(t)
                   for t in param_type.type_args):
                return self._match_protocol_type_args_with_inference(param_type, arg_type, inferred)

        # PtrType with TypeParamRef pointee (e.g., Ptr[T], Ptr[readonly[T]])
        if isinstance(param_type, PtrType):
            if not isinstance(arg_type, PtrType):
                return False
            if arg_type.is_readonly and not param_type.is_readonly:
                return False
            return self.match_type_with_inference(
                param_type.pointee, arg_type.pointee, inferred
            )

        # list[T] with nested TypeParamRef (e.g., list[T])
        if is_list(param_type):
            if is_list(arg_type):
                return self.match_type_with_inference(
                    param_type.type_args[0], arg_type.type_args[0], inferred
                )
            if isinstance(arg_type, PendingListType):
                return self.match_type_with_inference(
                    param_type.type_args[0], arg_type.element_type, inferred
                )
            return False

        # TupleType with TypeParamRef elements (e.g., tuple[T, T])
        if isinstance(param_type, TupleType):
            if not isinstance(arg_type, TupleType):
                return False
            if len(param_type.element_types) != len(arg_type.element_types):
                return False
            return all(
                self.match_type_with_inference(p, a, inferred, exact)
                for p, a in zip(param_type.element_types, arg_type.element_types)
            )

        # Array with TypeParamRef element or size (e.g., Array[T, N])
        if is_array(param_type):
            return self._match_array_with_inference(param_type, arg_type, inferred)

        # Span: recurse on element types directly so that readonly propagates into T.
        # Span[T] accepts both Span[X] (T=X) and Span[readonly[X]] (T=readonly[X]).
        # Done explicitly (not via the generic NominalType branch) so that readonly
        # and _match_record_with_inference would reject by name if it treated spans differently.
        if is_span(param_type):
            if is_span(arg_type):
                return self.match_type_with_inference(
                    param_type.type_args[0], arg_type.type_args[0], inferred
                )
            return False

        # NominalType (record) with type args (e.g., Box[T] nested)
        if isinstance(param_type, NominalType) and param_type.is_record and param_type.type_args:
            return self._match_record_with_inference(param_type, arg_type, inferred, exact)

        # (PtrType handled above, before list)

        # Optional[T] -- unwrap and recurse (bare T can coerce to Optional[T])
        if isinstance(param_type, OptionalType):
            if isinstance(arg_type, NoneType) and not any(
                    solves(inferred, name)
                    for name in _none_payload_params(param_type)):
                # The None arm takes it; a payload naming no parameter this
                # matching solves (`T | None` in a method of `C[T]`) has
                # nothing to bind.
                return True
            if isinstance(arg_type, OptionalType):
                inner_arg = arg_type.inner
            else:
                # A bare arg widening into the Optional slot: a Ref borrow
                # marker on it is incidental (a sema-NARROWED Optional field
                # read analyzes as Ref[T]) -- the slot's payload is by-value
                # storage, so binding the param to Ref[T] would emit a
                # val_or_ref<T> template arg against the T* the arg render
                # produces. The bare-T reference-preservation rule (Ref kept
                # for a bare TypeParamRef param) is unaffected.
                inner_arg = unwrap_ref_type(arg_type)
            return self.match_type_with_inference(
                param_type.inner, inner_arg, inferred, exact
            )

        # CallableType with TypeParamRef in param/return (e.g. Fn[[T], U] or Callable[[T], U])
        if is_callable_type(param_type):
            if not is_callable_type(arg_type):
                return False
            if len(param_type.param_types) != len(arg_type.param_types):
                return False
            # Positions naming a type parameter bind it -- this inference
            # is the call at hand's -- and the rest must fit.
            # A std::function's return is DECLARED, so it binds what a call
            # through it hands back, read as a def's declared return
            # (`contract_return`) -- a named function's signature already
            # carries that form. A template callable's return may be a
            # lambda body's expression type, which says no such thing.
            # The callable's declared parameter types and return bind
            # exactly, `Own` kept: `mk -> Own[P]` gives `Own[P]`,
            # `identity -> P` gives `P`.
            pairs = [*((pp, ap, "parameter") for pp, ap in
                       zip(param_type.param_types, arg_type.param_types)),
                     (param_type.return_type, arg_type.return_type, "return")]
            # Only an outermost callable whose signature adapts has soft
            # positions: a nested one's parameter is covariant again.
            adapts = (self._callable_pos is None
                      and not self._matching_expected
                      and (arg_type.is_template or param_type.is_template))
            outer = (self._callable_slot, self._callable_pos,
                     self._soft_param)
            self._callable_slot = param_type
            try:
                bound = True
                for pp, ap, pos in pairs:
                    if not contains_type_param(pp):
                        continue
                    self._callable_pos = pos
                    soft_at = adapts and pos == "parameter"
                    top = unwrap_readonly(unwrap_ref_type(unwrap_own(pp)))
                    self._soft_param = soft_at and isinstance(top,
                                                              TypeParamRef)
                    # The parameter's own access: a callable reading
                    # `readonly[list[X]]` takes a plain `list[X]` too. What
                    # the parameter spells inside binds as written.
                    if (soft_at and not self._soft_param
                            and not isinstance(unwrap_ref_type(pp),
                                               ReadonlyType)
                            and isinstance(unwrap_ref_type(ap),
                                           ReadonlyType)):
                        ap = unwrap_ref_type(ap).wrapped
                    if not self.match_type_with_inference(pp, ap, inferred,
                                                          exact=True):
                        bound = False
                        break
            finally:
                (self._callable_slot, self._callable_pos,
                 self._soft_param) = outer
            return (bound
                    and callable_value_fits(
                        arg_type, param_type, inherits=self.inherits_in_cpp,
                        wildcards=type_param_names(param_type)))

        # Own[T] wrapper -- unwrap and match T against arg (any type can be owned).
        # arg_type has already had a top-level Own stripped above.
        if isinstance(param_type, OwnType):
            if arg_was_owned:
                # An explicitly-owned arg (copy() / a fresh constructor result)
                # holds the storage form, so an inner borrow is incidental:
                # canonicalize Own[Ref[T]] (e.g. copy() of a subscript) to T
                # rather than binding the param to Ref[T].
                inner_arg = to_owned_storage_form(arg_type)
            else:
                # A bare arg keeps its Ref: a val_or_ref value passed into an
                # Own[T] param is an implicit copy whose reference form the
                # copy-warning / reference-passing path still needs.
                inner_arg = unwrap_readonly(arg_type)
            return self.match_type_with_inference(
                param_type.wrapped, inner_arg, inferred
            )

        # Generic recursive alias instance (e.g. Tree[T]): match alias identity,
        # then recurse on type args to infer the params.
        if isinstance(param_type, RecursiveAliasInstanceType):
            if (not isinstance(arg_type, RecursiveAliasInstanceType)
                    or param_type.qname != arg_type.qname
                    or len(param_type.type_args) != len(arg_type.type_args)):
                return False
            return all(
                self.match_type_with_inference(p, a, inferred)
                for p, a in zip(param_type.type_args, arg_type.type_args)
            )

        # None literal (NoneType) matches None annotation (VoidType)
        if isinstance(param_type, VoidType) and isinstance(arg_type, NoneType):
            return True

        # Concrete type -- check compatibility
        if self.types_match_for_inference(param_type, arg_type):
            return True

        # For concrete parameters in generic inference, allow the same
        # argument coercions used by normal call checking (e.g. int32 -> int64).
        arg_unwrapped = unwrap_readonly(arg_type)
        return resolve_coercion(arg_unwrapped, param_type, CoercionContext.ARG) is not None

    def protocol_type_args_of(
        self, arg_type: TpyType, protocol: NominalType,
        class_args: 'set[int] | None' = None,
        soft_args: 'set[int] | None' = None,
    ) -> list[TpyType | None] | None:
        """The type args `arg_type` instantiates `protocol` (by its name)
        with, aligned to the protocol's own type params -- `dict[int8,
        int32]` gives `[int8]` for `Iterable`. An entry is None where the
        conformer does not pin that param; None when nothing is known.
        `class_args`, when given, gets the positions whose open `T` a
        class argument of the conformer's signatures gave
        (`InferenceBindings.class_args`); `soft_args` those only a readonly
        member parameter gave (`_match_requirement_param`)."""
        # A readonly conformer offers its elements at that access: an
        # iteration protocol reads the element it lends readonly, a
        # structural one the members a readonly receiver can call.
        if (isinstance(unwrap_ref_type(unwrap_own(arg_type)), ReadonlyType)
                and isinstance(protocol, NominalType)
                and not is_protocol_type(unwrap_qualifiers(arg_type))):
            bare = unwrap_qualifiers(arg_type)
            if protocol.qualified_name() in ITERABLE_PROTOCOL_QNAMES:
                elem = get_iterable_element_type(arg_type, self.ctx.registry)
                if elem is not None:
                    return [elem]
            elif builtin_modules.get_extends_protocol_type_arg(
                    bare, protocol.name, registry=self.ctx.registry) is None:
                got = self._infer_protocol_type_arg_structurally(
                    bare, protocol, class_args, readonly_recv=True,
                    soft_args=soft_args)
                if got is not None:
                    return got
        # Mirror classify_protocol_conformance: conformance is on the
        # underlying record, not its Ref/readonly/Own wrapper.
        arg_type = unwrap_qualifiers(arg_type)
        # An iteration adapter pins what its element matches in the step
        # of the contract it offers (`adapter_contract`), `Own` peeled:
        # `Rows[T](Iterable[tuple[T, T]])` takes `T` from a
        # `tuple[int32, int32]` element. At a protocol with no `Iterable` /
        # `Iterator` ancestor the contract is inferred from as any
        # protocol argument is.
        found = (adapter_contract(arg_type, protocol)
                 if isinstance(protocol, NominalType) else None)
        if found is not None and found.standalone:
            arg_type = found.contract
        elif found is not None:
            elem, contract, _ = found
            if protocol.qualified_name() in (qnames.ITERABLE, qnames.ITERATOR):
                return [elem]
            pinned = InferenceBindings()
            if self.match_type_with_inference(
                    unwrap_own(contract.type_args[0]), elem, pinned):
                return [self.substitute_types(a, pinned)
                        if isinstance(a, TpyType)
                        and type_param_names(a) <= pinned.keys() else None
                        for a in protocol.type_args]
            if not is_protocol_type(arg_type):
                return None
        protocol_name = protocol.name
        # Resolve the protocol's OWN params positionally (aligned to the
        # protocol's type_params) from one of: the arg protocol's type_args,
        # an extends declaration (single-valued -- multi-param extends is not
        # resolved here), or structural inference from the conformer's methods.
        is_iterator = protocol.qualified_name() == "typing.Iterator"
        same_protocol = (
            is_protocol_type(arg_type) and arg_type.type_args
            and arg_type.qualified_name() == ("typing.Iterator" if is_iterator
                                              else protocol.qualified_name()))
        if same_protocol:
            return list(arg_type.type_args)
        if is_protocol_type(arg_type) and isinstance(arg_type, NominalType):
            # A sub-protocol instantiates each protocol it names
            # (`Counted[Own[R]]` is an `Iterable[Own[R]]`).
            ancestor = protocol_ancestor_at(arg_type, protocol)
            if ancestor is not None and ancestor.type_args:
                return list(ancestor.type_args)
        ext = builtin_modules.get_extends_protocol_type_arg(
            arg_type, protocol_name, registry=self.ctx.registry)
        if ext is not None:
            return [ext]
        return self._infer_protocol_type_arg_structurally(
            arg_type, protocol, class_args, soft_args=soft_args)

    def _match_protocol_type_args_with_inference(
        self,
        param_type: TpyType,
        arg_type: TpyType,
        inferred: dict[str, TpyType],
    ) -> bool:
        """Match a protocol with TypeParamRef type_args against arg_type (e.g., NativeIterable[T], Iterator[T])."""
        class_args: set[int] = set()
        soft_args: set[int] = set()
        elem_types = self.protocol_type_args_of(arg_type, param_type,
                                                class_args, soft_args)
        if not elem_types:
            return False

        def match_at(i: int, ta: TpyType, elem: TpyType,
                     exact: bool = False) -> bool:
            # A protocol argument a class argument gave binds as that
            # class argument does, through the ordinary merge.
            if i in class_args:
                return self._match_class_arg(ta, elem, inferred, exact)
            # One only a readonly member parameter gave binds `T` softly,
            # as that member read as a callable would.
            if (i in soft_args
                    and isinstance(unwrap_ref_type(ta), TypeParamRef)):
                return self._match_soft_param(ta, ReadonlyType(elem),
                                              inferred, exact)
            return self.match_type_with_inference(ta, elem, inferred, exact)

        # Single type_arg: recursive matching handles compound types like
        # NativeIterable[tuple[K, V]] where the type_arg is a TupleType.
        if len(param_type.type_args) == 1:
            elem = elem_types[0]
            return elem is not None and match_at(
                0, param_type.type_args[0], elem)
        # Multi-param: bind each bound type_arg to its matching protocol param
        # positionally. A None entry (protocol param the conformer didn't pin)
        # leaves that bound arg unresolved for the caller's reject loop; but a
        # conformer that pins NOTHING (every entry None) provided no evidence,
        # so fail like the single-param gate above rather than matching vacuously.
        bound_any = False
        for i, (ta, elem) in enumerate(zip(param_type.type_args, elem_types)):
            if elem is None:
                continue
            bound_any = True
            # A conformer's owned argument (`Own[X]`) binds as it says.
            if not match_at(i, ta, elem, isinstance(elem, OwnType)
                            and not elem.is_plain()):
                return False
        return bound_any

    def _infer_protocol_type_arg_structurally(
        self, arg_type: TpyType, protocol: NominalType,
        class_args: 'set[int] | None' = None, readonly_recv: bool = False,
        soft_args: 'set[int] | None' = None,
    ) -> list[TpyType | None] | None:
        """Infer a protocol's type args by matching method signatures structurally.
        `readonly_recv`: the conformer is read through a readonly receiver,
        so a mutable `@auto_readonly` clone is not among its members.

        Returns the protocol's params resolved positionally (aligned to the
        protocol's own type_params; an entry is None when the conformer's
        signatures don't pin that param), or None when arg_type conforms to
        nothing. Uses match_type_with_inference to unify protocol method
        signatures (containing TypeParamRefs like T) against the record's
        concrete method signatures. Handles all compound return/param types
        (Span, Optional, etc.).

        Also handles protocol-to-protocol inference: when arg_type is a protocol
        (e.g. Iterator[int32]) matching a different protocol (e.g. Iterable[T]),
        looks up the arg protocol's method signatures and matches them.
        """
        protocol_info = self.ctx.registry.protocol_for_type(protocol)
        if protocol_info is None or not protocol_info.type_params:
            return None

        # Protocol-to-protocol: arg is a protocol with concrete type args
        if is_protocol_type(arg_type) and isinstance(arg_type, NominalType) and arg_type.type_args:
            arg_protocol_info = protocol_info_of(arg_type)
            if arg_protocol_info is not None:
                return self._infer_protocol_type_arg_from_protocol(
                    arg_type, arg_protocol_info, protocol_info, class_args,
                    soft_args)

        record = self.ctx.registry.get_record_for_type(arg_type)
        if record is None:
            return None

        # A NominalType receiver binds each method at its MRO owner
        # (`bind_inherited_method`); pending containers (PendingListType
        # etc.) have no ancestors and need extract_type_params to surface
        # their own args.
        type_subst: dict[str, TpyType] = {}
        if record.type_params and not isinstance(arg_type, NominalType):
            extracted = builtin_modules.extract_type_params(arg_type)
            type_subst = {tp: extracted[tp] for tp in record.type_params if tp in extracted}

        def _substitute(t: TpyType) -> TpyType:
            t = unwrap_ref_type(t)
            if not type_subst:
                return t
            return self.substitute_types(t, type_subst)

        inferred = InferenceBindings()
        for method_sig in protocol_info.methods:
            for method_info in self.ctx.registry.get_method_overloads_with_parents(record, method_sig.name):
                if len(method_info.params) != len(method_sig.params):
                    continue
                # Through a readonly receiver only the members it may run
                # count: never the mutable clone of an `@auto_readonly`
                # pair, nor a member not declared readonly.
                if readonly_recv and (
                        method_info.is_auto_readonly_mutable_clone
                        or not readonly_receiver_may_run(method_info)):
                    continue
                if isinstance(arg_type, NominalType):
                    _, method_info = self.bind_inherited_method(
                        method_info, arg_type)
                ret = _substitute(method_info.return_type)
                self.match_type_with_inference(method_sig.return_type, ret, inferred)
                # Each parameter as declared, whichever of `@readonly` and
                # `readonly[...]` spells its access.
                for req, (_, proto_ptype), (_, record_ptype) in zip(
                    requirement_declared_params(method_sig, protocol_info),
                    method_sig.params, method_info.params
                ):
                    member_ptype = _substitute(record_ptype)
                    self._match_requirement_param(
                        req, declared_param(member_ptype,
                                            method_info.declares_whole_readonly),
                        inferred, (proto_ptype, member_ptype))
                break

        return _protocol_positions(inferred, protocol_info.type_params,
                                   class_args, soft_args)

    def _infer_protocol_type_arg_from_protocol(
        self,
        arg_type: NominalType,
        arg_protocol: 'ProtocolInfo',
        target_protocol: 'ProtocolInfo',
        class_args: 'set[int] | None' = None,
        soft_args: 'set[int] | None' = None,
    ) -> list[TpyType | None]:
        """Infer the target protocol's type args from an arg protocol's methods.

        Returns the target protocol's params resolved positionally (aligned to
        target_protocol.type_params; None per unpinned param). E.g. Iterator[int32]
        matching Iterable[T]: looks up Iterator's __iter__ method (returns Self =
        Iterator[int32]), matches against Iterable's __iter__ (returns Iterator[T])
        to infer T = int32.
        """
        # Build substitution for arg protocol: resolve Self and type params
        arg_subst: dict[str, TpyType] = {"Self": arg_type}
        if arg_protocol.type_params and arg_type.type_args:
            arg_subst.update(dict(zip(arg_protocol.type_params, arg_type.type_args)))

        inferred = InferenceBindings()
        for target_method in target_protocol.methods:
            for arg_method in arg_protocol.methods:
                if arg_method.name != target_method.name:
                    continue
                if len(arg_method.params) != len(target_method.params):
                    continue
                # Substitute arg protocol's type params + Self
                resolved_ret = self.substitute_types(arg_method.return_type, arg_subst)
                self.match_type_with_inference(
                    target_method.return_type, resolved_ret, inferred)
                # Each parameter as declared, as the structural path binds
                # (`_infer_protocol_type_arg_structurally`).
                arg_whole = requirement_whole_readonly(arg_method, arg_protocol)
                for target_param, (_, target_ptype), (_, arg_ptype) in zip(
                    requirement_declared_params(target_method, target_protocol),
                    target_method.params, arg_method.params
                ):
                    resolved_ptype = self.substitute_types(arg_ptype, arg_subst)
                    self._match_requirement_param(
                        target_param, declared_param(resolved_ptype, arg_whole),
                        inferred, (target_ptype, resolved_ptype))
                break

        return _protocol_positions(inferred, target_protocol.type_params,
                                   class_args, soft_args)

    def _match_requirement_param(self, req: DeclaredParam,
                                 member: DeclaredParam,
                                 inferred: InferenceBindings,
                                 spelled: tuple[TpyType, TpyType]) -> None:
        """Bind requirement parameter `req` from conformer member parameter
        `member`, both as declared. A readonly member at `x: T` takes the
        plain value too, as a callable argument's readonly parameter does:
        `T` binds softly to the core (`_agree_callable_readonly`), so a
        readonly argument raises it and a mutable one keeps it -- whatever
        the requirement's own access, since `T` also types the caller's
        other positions. Otherwise the cores bind. At a still-pending
        receiver (`match_pending_receiver_arg`) the two `spelled` types
        bind as written."""
        if self._hard_requirements:
            self.match_type_with_inference(*spelled, inferred)
            return
        if (member.readonly
                and isinstance(unwrap_ref_type(req.core), TypeParamRef)):
            self._match_soft_param(req.core, ReadonlyType(member.core),
                                   inferred)
            return
        self.match_type_with_inference(req.core, member.core, inferred)

    def _match_soft_param(self, pattern: TpyType, arg: TpyType,
                          inferred: dict[str, TpyType],
                          exact: bool = False) -> bool:
        """`match_type_with_inference` of type parameter `pattern` at the
        soft position (`_soft_param`) -- outside a callable's own
        positions and the expected type, which bind as written."""
        outer = self._soft_param
        self._soft_param = (self._callable_pos is None
                            and not self._matching_expected)
        try:
            return self.match_type_with_inference(pattern, arg, inferred,
                                                  exact)
        finally:
            self._soft_param = outer

    def _match_array_with_inference(
        self,
        param_type: NominalType,
        arg_type: TpyType,
        inferred: dict[str, TpyType],
    ) -> bool:
        """Match Array with TypeParamRef element or size (e.g., Array[T, N])."""
        if not is_array(arg_type):
            return False
        p_elem, p_size = param_type.type_args[0], param_type.type_args[1]
        a_elem, a_size = arg_type.type_args[0], arg_type.type_args[1]
        if not self.match_type_with_inference(p_elem, a_elem, inferred):
            return False
        return _match_value_arg(p_size, a_size, inferred)

    def _match_record_with_inference(
        self,
        param_type: NominalType,
        arg_type: TpyType,
        inferred: dict[str, TpyType],
        exact: bool = False,
    ) -> bool:
        """Match a generic record NominalType against arg_type (e.g., Box[T])."""
        # Type args are what inference solves for (Box[T] vs Box[int32]).
        if not (isinstance(arg_type, NominalType) and arg_type.is_record
                and same_class(arg_type, param_type)):
            return False
        if len(param_type.type_args) != len(arg_type.type_args):
            return False
        # An element of a container owning its elements (`dict`, `set`)
        # binds neutrally; a user class's type argument as its position
        # does, and one TPy emits takes an `Own[X]` argument exactly
        # (`Box[T]` against `Box[Own[P]]` is `T = Own[P]`, a class of its own).
        td = type_def_of(param_type)
        exact = exact and not (td is not None and td.owns_elements)
        identity = own_arg_is_identity(td)
        for pt, at in zip(param_type.type_args, arg_type.type_args):
            if isinstance(pt, TpyType) and isinstance(at, TpyType):
                if identity:
                    if not self._match_class_arg(
                            pt, at, inferred,
                            exact or _identity_arg_exact(at)):
                        return False
                elif not self.match_type_with_inference(pt, at, inferred,
                                                        exact):
                    return False
            elif not _match_value_arg(pt, at, inferred):
                return False
        return True

    def _match_class_arg(self, pt: TpyType, at: TpyType,
                         inferred: dict[str, TpyType], exact: bool) -> bool:
        """`match_type_with_inference` of an emitted generic class's type
        argument `at` (`own_arg_is_identity`) at `pt`: a parameter it binds
        to an open `T` is the class argument's `T`
        (`InferenceBindings.class_args`)."""
        if not self.match_type_with_inference(pt, at, inferred, exact):
            return False
        bare = unwrap_qualifiers(pt)
        if type(bare) is TypeParamRef and _bare_open_type_param(at):
            note_class_arg(inferred, bare.name)
        return True

    def _bind_direct_fixed_ints(
        self, name: str, bindings: list[tuple[TpyType, TpyType]],
        inferred: dict[str, TpyType], joined: set[str] | None,
    ) -> bool:
        """Bind type param `name` from the scalar fixed ints bound to it
        directly: their join under the one widening relation, the narrower
        arguments then converting like any argument. A binding the param
        already has from elsewhere (a container element, an explicit type
        argument) is invariant, so the scalars are matched against it one by
        one as before."""
        existing = inferred.get(name)
        if existing is not None and not isinstance(
                existing, (IntLiteralType, UnknownElementType)):
            return all(self.match_type_with_inference(ptype, arg, inferred)
                       for ptype, arg in bindings)
        join = join_numeric(arg for _, arg in bindings)
        if join is None:
            return False
        if joined is not None and any(arg != join for _, arg in bindings):
            joined.add(name)
        ptype = next(ptype for ptype, arg in bindings if arg == join)
        return self.match_type_with_inference(ptype, join, inferred)

    def types_match_for_inference(self, type_a: TpyType, type_b: TpyType) -> bool:
        """Check if two types match for inference consistency.

        Recurses element-wise through tuple/list/dict/set so that the
        literal-coercion rules below apply inside compound shapes -- not
        just at the top level.
        """
        if type_a == type_b:
            return True
        # A `Literal` side matches only a value of its set.
        if isinstance(type_b, LiteralType) and not isinstance(type_a, LiteralType):
            return type_b.admits(type_a)
        if isinstance(type_a, LiteralType) and not isinstance(type_b, LiteralType):
            return type_a.admits(type_b) if isinstance(type_b, IntLiteralType) else False
        if isinstance(type_a, IntLiteralType) and is_integer_type(type_b):
            return True
        if isinstance(type_b, IntLiteralType) and is_integer_type(type_a):
            return True
        if isinstance(type_a, IntLiteralType) and isinstance(type_b, IntLiteralType):
            return True
        if isinstance(type_a, FloatLiteralType) and is_float_type(type_b):
            return True
        if isinstance(type_b, FloatLiteralType) and is_float_type(type_a):
            return True
        if isinstance(type_a, FloatLiteralType) and isinstance(type_b, FloatLiteralType):
            return True
        if isinstance(type_a, PendingViewType) and isinstance(type_b, PendingViewType):
            return type_a.family is type_b.family
        if isinstance(type_a, PendingViewType):
            return type_b in (type_a.family.owned_type, type_a.family.view_type)
        if isinstance(type_b, PendingViewType):
            return type_a in (type_b.family.owned_type, type_b.family.view_type)
        if isinstance(type_a, TupleType) and isinstance(type_b, TupleType):
            if len(type_a.element_types) != len(type_b.element_types):
                return False
            return all(self.types_match_for_inference(a, b)
                       for a, b in zip(type_a.element_types, type_b.element_types))
        if is_list(type_a) and is_list(type_b):
            return self.types_match_for_inference(type_a.type_args[0], type_b.type_args[0])
        if is_dict(type_a) and is_dict(type_b):
            return (self.types_match_for_inference(type_a.type_args[0], type_b.type_args[0])
                    and self.types_match_for_inference(type_a.type_args[1], type_b.type_args[1]))
        if is_set(type_a) and is_set(type_b):
            return self.types_match_for_inference(type_a.type_args[0], type_b.type_args[0])
        return False

    def infer_type_params_for_function(
        self,
        func: FunctionInfo,
        arg_types: list[TpyType | None],
        *,
        slots: 'list[int | None]',
        expected_return_type: SlotHint | TpyType | None = None,
        explicit_type_args: 'tuple[TpyType | None, ...] | None' = None,
        joined: set[str] | None = None,
        literal: 'Callable[[TpyType], TpyType] | None' = None,
        own_sources: 'dict[str, int] | None' = None,
        check_bounds: bool = True,
    ) -> dict[str, TpyType] | None:
        """Infer type parameters from function arguments.

        `slots` gives the parameter each of `arg_types` binds (a bound call's
        `ArgBinding.evidence`).

        Returns dict of inferred type params (e.g., {"T": int32}) on success, None on failure.
        If expected_return_type is provided, unresolved params are matched against the return type
        (a `SlotHint` also says which of its positions an inferred local decides,
        and a fill-only one binds only what nothing else does -- `result_bindings`).
        If explicit_type_args is provided, pre-populates inferred with those (positional).
        A type param bound directly by scalar fixed ints of different widths
        binds to their join (`_bind_direct_fixed_ints`); its name is added to
        `joined`, when given, since the call then converts an argument.
        An int literal a type parameter binds takes the type `literal`
        gives (the call ranking's `CallRanking.literal_type`), by default
        `default_int_for_literal`. `own_sources`, when given, gets per type
        parameter an argument binds to a non-plain `Own[X]` the index (in
        `arg_types`) of the first argument whose match bound it so.
        `check_bounds` False leaves the bounds to the caller: a refusal
        that words the bound the arguments miss (`type_param_bound_error`).
        """
        return_hint = SlotHint.of(expected_return_type)
        # A fill-only hint prefers no protocol form for the result.
        expected_return_type = (return_hint.type if return_hint is not None
                                and not return_hint.is_fill else None)
        inferred = InferenceBindings(solvable=func.type_params)
        self._exact_origins = {}
        self._match_param = None
        if explicit_type_args:
            if len(explicit_type_args) > len(func.type_params):
                return None
            for tp, arg in zip(func.type_params, explicit_type_args):
                if arg is not None:  # None = _ wildcard, skip
                    inferred[tp] = arg
        # Scalar fixed-int bindings of a bare type param are joined after
        # every argument is seen, so the verdict cannot depend on their order.
        direct_ints: dict[str, list[tuple[TpyType, TpyType]]] = {}
        at = 0

        def match_arg(ptype: TpyType, arg_t: TpyType) -> bool:
            direct = _direct_fixed_int_binding(ptype, arg_t)
            if direct is not None:
                direct_ints.setdefault(direct[0], []).append((ptype, direct[1]))
                return True
            if own_sources is None:
                return self.match_type_with_inference(ptype, arg_t, inferred)
            before = dict(inferred)
            if not self.match_type_with_inference(ptype, arg_t, inferred):
                return False
            for name, t in inferred.items():
                if (name not in own_sources and isinstance(t, OwnType)
                        and not t.is_plain() and before.get(name) != t):
                    own_sources[name] = at
            return True

        none_arms: list[tuple[TpyType, TpyType]] = []
        for at, (slot, arg_t) in enumerate(zip(slots, arg_types)):
            if slot is None or arg_t is None:
                continue
            self._match_param = slot
            p = func.params[slot]
            ptype = p.type
            # A parameter naming no type parameter is evidence of nothing:
            # whether it takes its argument is the argument check's to say.
            if not contains_type_param(ptype):
                continue
            if _fills_none_arm(ptype, arg_t):
                none_arms.append((ptype, arg_t))
                continue
            if p.is_variadic:
                # A `*args` element: `varargs<T>` elements are bare-T slots,
                # so canonicalize the arg side (see to_bare_slot_form) --
                # the non-variadic ref-param path gets the equivalent strip
                # via the Ref-vs-Ref rule in match_type_with_inference.
                if not match_arg(operand_param_type(p),
                                 to_bare_slot_form(arg_t)):
                    return None
                continue
            # @value_ptr_coercion: Ptr[T] params accept T values, so match
            # the arg against the pointee type for inference purposes.
            match_type = ptype
            if func.value_ptr_coercion and isinstance(ptype, PtrType):
                match_type = ptype.pointee
                # A pointer names the STORAGE it points at, so a str/bytes
                # local whose storage the deduction has not spelled out yet
                # contributes the storage it decided on -- never the
                # "undecided" binding type, whose display is the owned name.
                arg_t = self.ctx.view_storage_verdict(arg_t) or arg_t
            if not match_arg(match_type, arg_t):
                return None

        for name, bindings in direct_ints.items():
            if not self._bind_direct_fixed_ints(name, bindings, inferred, joined):
                return None

        # Fallback: infer remaining params from expected return type
        if return_hint is not None and func.return_type is not None:
            inferred.update(self.result_bindings(
                func.return_type, func.type_params, inferred, return_hint,
                func=func))
            self.raise_callback_readonly(func.return_type, inferred,
                                         return_hint)

        if not self._bind_none_arms(none_arms, inferred):
            return None

        # LHS-hint @dynamic-protocol preference for function-call inference;
        # mirrors the equivalent block in `infer_type_params_for_record`.
        if expected_return_type is not None and func.return_type is not None:
            self._apply_lhs_hint_to_function_return(
                func.return_type, expected_return_type, inferred
            )

        # Associated-type inference: a param still unresolved after arg
        # matching may appear only inside a sibling's generic-protocol bound
        # (`T: ThreadTask[R]` -- T inferred, R not). Solve it by unifying the
        # protocol's member signatures against the inferred conformer, the
        # same machinery protocol-typed params use. Gated to bounds that
        # still name an unresolved param, so it cannot change the outcome of
        # a call that already infers.
        # MUST run before the resolve-pending loop below: a `-> None` conformer
        # binds a sibling to VoidType, which that loop canonicalizes to NONE so
        # it matches an explicit `None` type arg -- reordering silently
        # mis-instantiates the fire-and-forget case.
        if func.type_param_bounds:
            unresolved = {tp for tp in func.type_params if tp not in inferred}
            if unresolved:
                for carrier, bound in func.type_param_bounds.items():
                    if not (isinstance(bound, NominalType)
                            and is_protocol_type(bound) and bound.type_args):
                        continue
                    if not any(isinstance(ta, TpyType)
                               and contains_type_param(ta, unresolved)
                               for ta in bound.type_args):
                        continue
                    conformer = inferred.get(carrier)
                    if conformer is None or isinstance(conformer, UnknownElementType):
                        continue
                    # The bound is asked of the type an `Own[X]` owns.
                    self._match_protocol_type_args_with_inference(
                        bound, unwrap_own(conformer), inferred)

        if not self.close_inferred(
                inferred, func.type_params,
                literal=literal or self.ctx.default_int_for_literal,
                spelled=frozenset(
                    tp for tp, arg in zip(func.type_params,
                                          explicit_type_args or ())
                    if arg is not None),
                type_param_defaults=func.type_param_defaults,
                type_param_bounds=func.type_param_bounds):
            return None
        # A call binding the callee's own type parameter to the enclosing
        # body's integer parameter has no C++ render (a generic function's
        # parameters are types: TODO.md "Integer type parameters of a generic
        # function"); only a hole (`fill_type_holes`) binds one.
        if any(isinstance(inferred.get(tp), TypeParamRef)
               and inferred[tp].kind == TypeParamKind.INT
               for tp in func.type_params):
            return None

        for param_name, type_arg in inferred.items():
            if check_bounds and param_name in func.type_param_bounds:
                if not self.protocols.satisfies_bound(
                        type_arg, func.type_param_bounds[param_name], inferred):
                    # Return None to signal inference failure (allows overload resolution to try other candidates)
                    return None

        return inferred

    def close_inferred(
        self, inferred: 'InferenceBindings', type_params: 'Sequence[str]', *,
        literal: 'Callable[[TpyType], TpyType]',
        spelled: frozenset[str] = frozenset(),
        type_param_defaults: 'Mapping[str, str] | None' = None,
        type_param_bounds: 'Mapping[str, TpyType] | None' = None,
    ) -> bool:
        """Close the bindings matching left for `type_params`: pending and
        literal kinds resolved (an int literal through `literal`), the
        `@type_param_default` and `U: T` fallbacks applied, the constraint
        kinds settled (`settle_inferred`; `spelled` names the positions
        written out). False when a parameter is left unbound or bound only
        by an empty literal. The one tail of a call's inference and of a
        hole's (`fill_type_holes`)."""
        # Resolve pending types for codegen.
        # A literal nested in a binding (a tuple element) stays a literal
        # marker here: the arguments are classified against the binding, and
        # the commit resolves it (`resolve_inferred_type_arg`).
        for k, v in list(inferred.items()):
            if isinstance(v, (IntLiteralType, FloatLiteralType)):
                inferred[k] = resolve_int_literals(v, literal)
            elif isinstance(v, PendingListType):
                # Resolve PendingListType to list
                elem_type = v.element_type
                if isinstance(elem_type, (IntLiteralType, FloatLiteralType)):
                    elem_type = resolve_int_literals(elem_type, literal)
                inferred[k] = make_list(elem_type)

        # An empty container literal pins T to UnknownElementType but
        # carries no real evidence -- treat it like an absent arg so the
        # @type_param_default fallback applies.
        if type_param_defaults:
            for tp in type_params:
                if tp not in type_param_defaults:
                    continue
                current = inferred.get(tp)
                if current is not None and not isinstance(current, UnknownElementType):
                    continue
                sentinel = type_param_defaults[tp]
                if sentinel == qnames.DEFAULT_INT:
                    inferred[tp] = self.ctx.default_int_type
                else:
                    raise ValueError(f"Unknown type_param_default sentinel: {sentinel!r}")

        # `U: T` with U arg-inferred but T unconstrained: default T to U.
        # Sound because U trivially satisfies its own bound when used as T,
        # and gives hint-free bounded-factory calls (`x = f(v)` where f is
        # `def f[U: T](v: Own[U]) -> Own[Box[T]]`) a defined inference
        # outcome instead of "Cannot infer T". Multi-step chains
        # (`V: U`, `U: T`) iterate to a fixed point.
        if type_param_bounds:
            changed = True
            while changed:
                changed = False
                for u_name, bound in type_param_bounds.items():
                    if not isinstance(bound, TypeParamRef):
                        continue
                    t_name = bound.name
                    if t_name in inferred:
                        continue
                    src = inferred.get(u_name)
                    if src is not None and not isinstance(src, UnknownElementType):
                        inferred.bind_as(t_name, u_name)
                        changed = True

        # Reject leftover UnknownElementType: letting it ride through
        # substituted param types surfaces later as the indirect
        # pending-list resolver error; failing here lets the caller emit
        # a clean "Cannot infer type arguments" diagnostic instead.
        for tp in type_params:
            if tp not in inferred:
                return False
            if isinstance(inferred[tp], UnknownElementType):
                return False

        settle_inferred(inferred, spelled)
        for k, v in list(inferred.items()):
            if isinstance(v, VoidType):
                # A `-> None` callable or conformer method binds VoidType,
                # also through a borrow or `Own` constraint; the explicit
                # `None` type arg spells NoneType -- canonicalize so both
                # forms produce the same instantiation.
                inferred[k] = NONE
        return True

    def hole_params(self, pattern: TpyType) -> 'HoleParams':
        """`pattern` with each hole a fresh type parameter, and those
        parameters by hole id: the signature of the call `f[_](v)` a
        declaration's value is typed and bound as."""
        names: dict[int, TypeParamRef] = {}
        # A local's annotation meets the module's aliases only where it is
        # resolved, after this.
        assert self.ctx.finalize_written_type is not None
        params_pattern = replace_holes(
            self.ctx.finalize_written_type(pattern),
            lambda h: names.setdefault(h.hole_id, hole_param(h)))
        return params_pattern, names

    def fill_type_holes(self, pattern: TpyType, value_type: TpyType,
                        written: 'WrittenAnnotation', *,
                        warn_node: 'TpyExpr | TpyStmt | None',
                        at: 'TpyExpr | TpyStmt | SourceLocation',
                        params: 'HoleParams | None' = None,
                        value: 'TpyExpr | None',
                        leaf_value_type: TpyType | None = None,
                        ) -> TpyType | None:
        """`pattern`, the part of declaration annotation `written` the
        value fills, with each hole filled from `value_type`, the type of
        the declaration's value: the binding a call `f[_](v)` makes for
        `def f[H](v: P[H])`, every hole a fresh type parameter and the
        rest of the pattern rigid. An int literal a hole takes gets the
        default int (`warn_node` warns once when it does not fit, as the
        unannotated binding does). The annotation is then resolved again
        with the holes filled (`resolve_filled_annotation`), so it is the
        spelled twin's, refused or warned at `at` as that one is. None
        when the value leaves a hole open (`[]`, or `None` alone at an
        Optional's `None` arm). `params` is `hole_params(pattern)` when the
        caller already made it.

        A str/bytes view a hole's fill holds takes its family's owning
        class where `value`, the declaration's value, builds it
        (`_own_built_views`): `list[_ | None] = [p.strip()]` owns, as
        `list[str | None]` does, while `list[_] = vs` shares `vs`.
        `leaf_value_type` is `value`'s type when `value` is a leaf the
        expression table does not type yet (a field's default, a literal
        or a constant, checked later): it supplies only the value itself,
        so a field `_ | None` owns a view default as a local's does, and a
        whole `_` keeps it."""
        params_pattern, names = params or self.hole_params(pattern)
        # The value as the spelled declaration's own check reads it: a
        # borrow of it and its top-level readonly are the binding's (a
        # local's readonly is deduced from its initializer), not its type.
        while isinstance(value_type, (RefType, ReadonlyType)):
            value_type = value_type.wrapped
        # An enclosing `T` binds here too and is dropped below (no
        # `solvable`), so a disagreeing value meets the twin's own check.
        inferred = InferenceBindings()
        direct = _direct_fixed_int_binding(params_pattern, value_type)
        if direct is not None:
            if not self._bind_direct_fixed_ints(
                    direct[0], [(params_pattern, direct[1])], inferred, None):
                return None
        elif not self.match_type_with_inference(
                params_pattern, value_type, inferred):
            return None

        def literal(t: TpyType) -> TpyType:
            return self.ctx.default_int_for_literal(t, warn_node=warn_node)

        # Only the holes are solved: an enclosing `T` the pattern spells is
        # rigid, so a value disagreeing with it is refused where the filled
        # declaration checks its value, as the spelled twin's is. A hole
        # stands for the type as the source would spell it: one bound to an
        # enclosing `T` is `T`, not its storage form.
        hole_params = [p.name for p in names.values()]
        inferred = inferred.subset(hole_params)
        if any(isinstance(inferred.get(name), NoneType)
               for name in _optional_payload_params(params_pattern)):
            # Unlike a call, which binds such a parameter when nothing else
            # does, a hole is the declaration's own type: the `None` an
            # Optional's `None` arm takes says nothing about it, at any
            # depth (`list[_ | None] = [None]`).
            return None
        if not self.close_inferred(inferred, hole_params, literal=literal,
                                   spelled=frozenset(hole_params)):
            return None
        hole_paths: dict[str, list[tuple[int, ...]]] = {}
        if value is not None:
            def spot(path: tuple[int, ...], t: TpyType) -> TpyType | None:
                if isinstance(t, TypeParamRef) and t.name in hole_params:
                    hole_paths.setdefault(t.name, []).append(path)
                    return t
                return None
            _map_value_parts(params_pattern, (), spot)
        fills: dict[int, TpyType | int] = {}
        for hole_id, param in names.items():
            fill = _pending_view_classes(
                resolve_inferred_type_arg(inferred[param.name], literal))
            if param.name in hole_paths:
                assert value is not None
                whole = (isinstance(params_pattern, TypeParamRef)
                         and params_pattern.name == param.name)
                fill = self._own_built_views(fill, hole_paths[param.name],
                                            value, whole=whole,
                                            leaf_type=leaf_value_type)
            if contains_unknown_element(fill):
                return None
            fills[hole_id] = fill
        filled = self.resolve_filled_annotation(written, fills, at)
        # The part `pattern` is: inside the one `Final` / `ClassVar` /
        # `ClassVar[Final]` wrapper it holds.
        unwrapped = try_unwrap_class_constant(filled)
        return unwrapped.inner if unwrapped is not None else filled

    def _own_built_views(self, fill: TpyType | int,
                        hole_at: list[tuple[int, ...]], value: 'TpyExpr',
                        *, whole: bool = False,
                        leaf_type: TpyType | None = None) -> TpyType | int:
        """`fill`, the type of a hole at child paths `hole_at` of `value`,
        with each str/bytes view it holds its family's owning class where a
        literal or comprehension position of `value` supplies that view
        directly (`[v]`, `[s.strip() for s in xs]`), as the spelled
        `list[str]` twin takes it; a view inside the type of anything else
        (a name, a call result, `[vs]`) keeps that value's type. A view the
        value itself is, under an Optional or a union, owns whatever supplies
        it (`o: _ | None = v`), as `str | None` does. A `whole` hole (`x: _ = v`)
        leaves the view the value itself is to the unannotated binding's
        view rule, as `x = v` does. A `leaf_type` value supplies only
        itself, at the empty path, with that type."""
        def supplies(path: tuple[int, ...]) -> bool:
            if leaf_type is None:
                return self._supplies_view(value, path)
            return not path and view_owned_leaf(
                unwrap_qualifiers(leaf_type)) is not None

        def decide(sub: tuple[int, ...], t: TpyType) -> TpyType | None:
            owner = view_owned_leaf(t)
            if owner is None:
                return None
            if whole and not sub:
                return t
            if any(supplies(path + sub) for path in hole_at):
                return owner
            return t
        return _map_value_parts(fill, (), decide)

    def _supplies_view(self, value: 'TpyExpr', path: tuple[int, ...]
                       ) -> bool:
        """Whether some expression of `value` supplies the view at child
        path `path` itself: one whose own type is the view, reached down
        literal / comprehension positions (and at the empty path, the
        value under `_ | None` itself) with no path left. A `None` fills
        an Optional's None arm, not the view; an expression stopped at
        with path left (`vs`, `list()`) or one whose type wraps the view
        (`o` of type `StrView | None`) gives a part of a value whose type
        it already has."""
        return any(
            not rest and view_owned_leaf(unwrap_qualifiers(
                self.ctx.get_expr_type(supplier))) is not None
            for supplier, rest in path_reach(value, path, arms=True))

    def resolve_filled_annotation(
            self, written: 'WrittenAnnotation', fills: dict[int, TpyType | int],
            at: 'TpyExpr | TpyStmt | SourceLocation') -> TpyType:
        """Declaration annotation `written` resolved again with each hole
        filled (`TypeResolver.resolve_written`): its construction rules'
        refusals and warnings are the spelled twin's, reported at `at`.
        Its Send / Sync assertions are asked once the records they can
        reach are solved, as the spelled field's would be, its type
        meanwhile the one it has once they hold."""
        resolver = self.ctx.parser_resolver
        assert resolver is not None
        loc = at if isinstance(at, SourceLocation) else at.loc
        unsolved = records_unsolved()

        def resolve(assume: bool) -> TpyType:
            try:
                typ, warnings = resolver.resolve_written(
                    written, fills, assume_markers=assume)
            except ParseError as e:
                raise SemanticError(e.message, e.loc or loc)
            if not assume or not unsolved:
                for message, where in warnings:
                    self.ctx.warning_from_loc(message, where or loc)
            return typ

        typ = resolve(unsolved)
        if unsolved:
            self.ctx.after_types(lambda: resolve(False))
        assert self.ctx.finalize_written_type is not None
        return self.ctx.finalize_written_type(typ)

    def _bind_none_arms(self, none_arms: list[tuple[TpyType, TpyType]],
                        inferred: dict[str, TpyType]) -> bool:
        """Bind what the `None` arguments at Optional parameters
        (`_fills_none_arm`) alone decide: a type parameter nothing else
        bound. False when one does not match."""
        for ptype, none_t in none_arms:
            only_none = InferenceBindings(
                solvable=getattr(inferred, 'solvable', None))
            if not self.match_type_with_inference(ptype, none_t, only_none):
                return False
            for name, t in only_none.items():
                inferred.setdefault(name, t)
        return True

    def infer_type_params_for_record(
        self,
        record: RecordInfo,
        params: 'Sequence[ParamInfo]',
        evidence: 'list[tuple[int, TpyType]]',
        expected_type: SlotHint | TpyType | None = None,
        explicit_type_args: tuple['TpyType | None', ...] | None = None,
    ) -> dict[str, TpyType] | None:
        """Infer type parameters from constructor arguments for user-defined generic record.

        `evidence` pairs each argument's type with the index of the
        constructor parameter of `params` it binds (the construction's
        `ArgBinding`), `params` spelled in the record's own type
        parameters.
        Returns dict of inferred type params (e.g., {"T": int32}) on success, None on failure.
        If expected_type is provided, unresolved params are matched against the record type
        pattern (a fill-only hint binds only what nothing else does -- `result_bindings`).
        If explicit_type_args is provided, pre-populates inferred with those (positional, None = skip).
        """
        hint = SlotHint.of(expected_type)
        inferred = InferenceBindings()
        if explicit_type_args:
            if len(explicit_type_args) > len(record.type_params):
                return None
            for tp, arg in zip(record.type_params, explicit_type_args):
                if arg is not None:
                    inferred[tp] = arg
        none_arms: list[tuple[TpyType, TpyType]] = []
        for i, arg_type in evidence:
            ptype = params[i].type
            # A parameter naming no type parameter is evidence of nothing.
            if arg_type is None or not contains_type_param(ptype):
                continue
            if _fills_none_arm(ptype, arg_type):
                none_arms.append((ptype, arg_type))
                continue
            # A record field is owned storage, so a constructor arg binds the
            # storage form -- a borrowed element (Ref[T]) must not leak into the
            # record's type argument (Record[Ref[T]]).
            if not self.match_type_with_inference(
                    ptype, to_owned_storage_form(arg_type), inferred):
                return None

        # Fallback: infer remaining params from expected type
        if hint is not None:
            inferred.update(self.result_bindings(
                self.record_pattern(record), record.type_params, inferred,
                hint))
            self.raise_callback_readonly(self.record_pattern(record),
                                         inferred, hint)
        if not self._bind_none_arms(none_arms, inferred):
            return None

        # Verify all type params were inferred
        for tp in record.type_params:
            if tp not in inferred:
                return None
        spelled = {tp for tp, arg in zip(record.type_params,
                                         explicit_type_args or ())
                   if arg is not None}
        if hint is not None and not hint.is_fill:
            # The slot's own spelling of an open `T` (`heap: list[Entry[T]]`
            # taking `Entry(x)`) is what the construction instantiates.
            exp = unwrap_qualifiers(hint.type)
            if (isinstance(exp, NominalType)
                    and exp.qualified_name() == record.qualified_name()):
                spelled |= {tp for tp, h in zip(record.type_params,
                                                exp.type_args)
                            if type(h) is TypeParamRef
                            and isinstance(inferred.get(tp), TpyType)
                            and unwrap_ref_type(inferred[tp]) == h}
        settle_inferred(inferred, frozenset(spelled))

        # LHS-hint @dynamic-protocol preference (structural conformer -> Adapter
        # wrap at call site). See `_apply_dyn_hint_at_position` for the gate.
        # A fill-only hint prefers no protocol form.
        if hint is not None and not hint.is_fill:
            exp = unwrap_qualifiers(hint.type)
            if (isinstance(exp, NominalType)
                    and exp.qualified_name() == record.qualified_name()
                    and len(exp.type_args) == len(record.type_params)):
                for tp, hint_t in zip(record.type_params, exp.type_args):
                    self._apply_dyn_hint_at_position(tp, hint_t, inferred)

        return inferred

    def _apply_dyn_hint_at_position(
        self, tp_name: str, hint_t: TpyType, inferred: dict[str, TpyType]
    ) -> None:
        # Skip if the inferred concrete inherits the hint protocol -- Covariant[T]
        # uplift handles it. Otherwise generic records that allocate with raw
        # unsafe_alloc (e.g. Tagged in covariant_custom) would break since
        # unsafe_alloc can't allocate sizeof(abstract_base).
        if tp_name not in inferred:
            return
        if not (isinstance(hint_t, NominalType) and is_dyn_protocol(hint_t)):
            return
        inferred_t = inferred[tp_name]
        if isinstance(inferred_t, NominalType) and is_dyn_protocol(inferred_t):
            return
        if self._inherits_protocol(inferred_t, hint_t):
            return
        inferred[tp_name] = hint_t

    def _apply_lhs_hint_to_function_return(
        self, ret_pattern: TpyType, hint: TpyType, inferred: dict[str, TpyType]
    ) -> None:
        # Recurse so nested generics (e.g. `Own[List[Wrapper[T]]]`) get the
        # switch too, not just the top-level wrapper.
        ret_pattern = unwrap_qualifiers(ret_pattern)
        hint = unwrap_qualifiers(hint)
        if not (isinstance(ret_pattern, NominalType) and isinstance(hint, NominalType)):
            return
        if ret_pattern.qualified_name() != hint.qualified_name():
            return
        if len(ret_pattern.type_args) != len(hint.type_args):
            return
        for r_arg, h_arg in zip(ret_pattern.type_args, hint.type_args):
            if isinstance(r_arg, TypeParamRef):
                self._apply_dyn_hint_at_position(r_arg.name, h_arg, inferred)
            else:
                self._apply_lhs_hint_to_function_return(r_arg, h_arg, inferred)

    def _seed_subst(
        self, pattern: TpyType, hint: TpyType,
    ) -> dict[str, TpyType]:
        """Match a TPRef-bearing ``pattern`` against ``hint`` and return the
        useful inferred bindings.

        Internal helper shared by ``seed_subst_from_return_hint`` (function /
        method calls; pattern = ``func.return_type``) and
        ``seed_subst_from_record_pattern`` (record constructors; pattern =
        ``NominalType(record.name, [TypeParamRef(tp) for tp ...])``).

        Strips Own/Readonly/Ref qualifiers from both sides (mirrors
        ``_apply_lhs_hint_to_function_return``) so a ``readonly[Container[T]]``
        LHS hint or an ``Own[Container[T]]`` return type still seeds correctly.
        ``match_type_with_inference`` mutates its accumulator even on branches
        that ultimately return False, so the match runs into a temporary dict
        and the bindings are committed only on overall success -- prevents a
        structurally-shaped but inner-mismatched LHS hint from leaking partial
        seed bindings.
        """
        p = unwrap_qualifiers(pattern)
        h = unwrap_qualifiers(hint)
        tmp = InferenceBindings()
        if not self.match_expected_with_inference(p, h, tmp):
            return {}
        # A seed is a hint, not a constraint: the types the hint names (an
        # exact class argument's entry is the argument itself).
        settle_inferred(tmp, frozenset(tmp))
        return {k: v for k, v in tmp.items() if _is_useful_seed_binding(v)}

    def compute_representational_subst_params(
        self, fi: FunctionInfo, inferred_type_args: tuple[TpyType, ...],
    ) -> 'frozenset[str] | None':
        """Decide which marked type-params need adapter substitution at codegen.

        Reads ``fi.root.representational_type_params`` (set by sema body
        analysis when ``Ptr[U] -> Ptr[T]`` coerces in the callee body) and,
        for each marked U, returns U iff its substituted bound is a @dynamic
        protocol structurally satisfied by the inferred U (i.e., the concrete
        u_sub does NOT C++-inherit the protocol -- the Adapter wrap is then
        required so the body's pointer upcast becomes valid).

        Result is stored on the call AST node
        (``TpyCall.representational_subst_params`` /
        ``TpyMethodCall.representational_subst_params``) so codegen reads
        the decision instead of re-deriving it across multiple emission sites.
        Returns ``None`` when no marked param needs the adapter detour.
        """
        canonical = fi.root
        marked = canonical.representational_type_params
        if not marked or not inferred_type_args or not fi.type_params:
            return None
        subst = dict(zip(fi.type_params, inferred_type_args))
        result: set[str] = set()
        for tp_name in fi.type_params:
            if tp_name not in marked:
                continue
            bound = canonical.type_param_bounds.get(tp_name)
            if bound is None:
                continue
            t_sub = self.substitute_type_params(bound, subst)
            if not is_dyn_protocol(t_sub):
                continue
            u_sub = subst[tp_name]
            if not isinstance(u_sub, NominalType) or not u_sub.is_user_record:
                continue
            if self.protocols.directly_implements_dynamic(u_sub, t_sub):
                continue
            result.add(tp_name)
        return frozenset(result) if result else None

    @staticmethod
    def drop_inferred_non_int_defaults(func: FunctionInfo,
                                       bindings: dict[str, TpyType],
                                       seeded: frozenset[str],
                                       ) -> dict[str, TpyType]:
        """`bindings` from a return hint, less what an INFERRED local's type
        (`seeded`) gives a type param with an integer `@type_param_default`
        that no parameter mentions (`round[T](x: float) -> T`), unless that
        is an integer. Nothing but the return picks such a param, so a
        float, `bool` or `float | None` local would turn `round(2.7)` into
        its own type where CPython returns an int; the default applies
        instead. An integer local still picks the width."""
        if not seeded or not func.type_param_defaults:
            return bindings
        return {
            tp: t for tp, t in bindings.items()
            if not (tp in seeded and tp in func.type_param_defaults
                    and numeric_kind(t) is not NumKind.INT
                    and not any(contains_type_param(p.type, {tp})
                                for p in func.params))}

    def result_bindings(self, pattern: TpyType, type_params: 'Sequence[str]',
                        inferred: dict[str, TpyType], expected: SlotHint, *,
                        func: FunctionInfo | None = None,
                        ) -> dict[str, TpyType]:
        """What matching a call's result `pattern` against the type its
        context expects adds to `inferred`, the arguments' bindings.

        An expected type (the slot hint) binds every param the arguments
        left open, may refine what a literal bound, and gives a
        `@type_param_default` param of `func` what
        `drop_inferred_non_int_defaults` lets it. A fill-only hint (an
        overload's declared parameter type, `SlotHint.fill`) binds only the
        params that neither the arguments nor a default bind -- the one
        thing it types in a generic function or record construction."""
        fill = expected.is_fill
        defaults = func.type_param_defaults if func is not None else {}
        unbound = {tp for tp in type_params if tp not in inferred
                   and not (fill and tp in defaults)}
        if not unbound:
            return {}
        pattern = unwrap_own(pattern)
        # A parameter type may carry readonly / reference qualifiers a
        # local's type does not.
        exp = unwrap_qualifiers(expected.type) if fill else unwrap_own(expected.type)
        trial = InferenceBindings(inferred)
        self.match_type_with_inference(pattern, exp, trial)
        if fill:
            return trial.subset(unbound)
        if func is None:
            return trial
        return trial.subset(self.drop_inferred_non_int_defaults(
            func, trial, params_at_inferred(pattern, expected)))

    def raise_callback_readonly(self, pattern: TpyType,
                                inferred: InferenceBindings,
                                expected: SlotHint) -> None:
        """Raise a type parameter only a readonly callback bound to `P`
        (`InferenceBindings.callable_readonly`) to `readonly[P]` when every
        match of the call's result `pattern` against the destination (the
        expected type, an Optional's payload, each union member) that binds
        it over the same core `P` binds `readonly[P]`. Each match runs with
        every parameter open on a throwaway copy, and only that raise is
        read from it, so the destination never changes a width, a default
        or another type argument the call's arguments decide."""
        soft = [n for n in inferred.callable_readonly if n in inferred]
        if not soft:
            return
        pat = unwrap_qualifiers(pattern)
        exp = unwrap_qualifiers(expected.type)
        dests = [exp]
        if not isinstance(pat, (OptionalType, UnionType)):
            if isinstance(exp, OptionalType):
                dests.append(unwrap_qualifiers(exp.inner))
            elif isinstance(exp, UnionType):
                dests.extend(unwrap_qualifiers(m) for m in exp.members
                             if not isinstance(m, NoneType))
        # A failed match's partial bindings count, as `result_bindings`
        # keeps them.
        trials = []
        for dest in dests:
            trial = InferenceBindings(solvable=inferred.solvable)
            self.match_expected_with_inference(pat, dest, trial)
            trials.append(trial)
        for name in soft:
            before = inferred[name]
            core = _constraint_core(before)[0]
            got = [g for g in (_constraint_core(t[name])[0]
                               for t in trials
                               if isinstance(t.get(name), TpyType))
                   if unwrap_readonly(g) == core]
            if got and all(isinstance(g, ReadonlyType) for g in got):
                inferred[name] = _with_constraint_core(before,
                                                       ReadonlyType(core))
                inferred.callable_readonly.discard(name)

    @staticmethod
    def record_pattern(record: RecordInfo) -> NominalType:
        """`record` over its own type params, `Box[T]` for `class Box[T]`.
        Each ref carries its kind and bound, so an INT-kind param (Array's
        N) pairs against an integer value when matched."""
        kinds = record.type_param_kinds or [TypeParamKind.TYPE] * len(record.type_params)
        return NominalType(
            record.name,
            tuple(TypeParamRef(tp, bound=record.type_param_bounds.get(tp),
                               kind=kinds[i])
                  for i, tp in enumerate(record.type_params)),
            _module_qname=record.qualified_name())

    def seed_subst_from_return_hint(
        self, func: FunctionInfo,
        expected_return_type: SlotHint | TpyType | None,
    ) -> ReturnSeed:
        """Pre-bind type params by matching ``expected_return_type`` against
        ``func.return_type``. Used to give nested generic call args a hint
        that reflects the LHS-derived outer type before arg-driven inference
        has any evidence to contribute. The seed records which bindings an
        inferred local's type decided (``ReturnSeed.seeded``).

        For each unbound method-local type param `U` with a bound `B`, if
        substituting the seed into `B` yields a concrete type, default `U =
        B[seed]`. U=B trivially satisfies the bound (B <: B); the arg-driven
        inference may later refine U to a more specific subtype of B.
        Without this, a bounded-factory call with a nested generic arg --
        `f[U: T](v: Own[U])` called with `f(Box(Cat(...)))` against an LHS
        `Box[Greeter]` -- would analyze the inner arg with no type-arg hint
        and infer `U=Box[Cat]` instead of `Box[Greeter]`.
        """
        hint = SlotHint.of(expected_return_type)
        if hint is None or func.return_type is None:
            return ReturnSeed()
        if not func.type_params:
            return ReturnSeed()
        seed = self._seed_subst(func.return_type, hint.type)
        seeded = set(params_at_inferred(func.return_type, hint) & seed.keys())
        seed = self.drop_inferred_non_int_defaults(func, seed,
                                                   frozenset(seeded))
        if seed and func.type_param_bounds:
            for tp in func.type_params:
                if tp in seed:
                    continue
                bound = func.type_param_bounds.get(tp)
                if bound is None:
                    continue
                # A type param that is an Fn-param's return (e.g. K in
                # `key: Fn[[T], K]`) must stay unseeded so the lambda hint keeps
                # the TypeParamRef; seeding it to its bound pre-empts body-type
                # inference.
                if any(
                    is_callable_type(unwrap_ref_type(p.type))
                    and contains_type_param(unwrap_ref_type(p.type).return_type, {tp})
                    for p in func.params
                ):
                    continue
                substituted = self.substitute_type_params(bound, seed)
                if not contains_type_param(substituted):
                    seed[tp] = substituted
                    if contains_type_param(bound, seeded):
                        seeded.add(tp)
        return ReturnSeed(seed, frozenset(seeded & seed.keys()))

    def seed_subst_from_record_pattern(
        self, record: RecordInfo, expected_type: SlotHint | TpyType | None,
    ) -> ReturnSeed:
        """Pre-bind type params by matching ``expected_type`` against a
        ``NominalType(record.name, [TypeParamRef(tp) ...])`` pattern.

        Record-constructor analogue of ``seed_subst_from_return_hint``: gives
        constructor args a contextual hint reflecting the LHS-derived outer
        type before arg-driven inference has any evidence to contribute.
        Lets nested generic chains like ``Rc.new(Box(Box(Dog(...))))`` resolve
        through the inner Box's args, not just the outer Rc.new's.
        """
        hint = SlotHint.of(expected_type)
        if hint is None or not record.type_params:
            return ReturnSeed()
        pattern = self.record_pattern(record)
        subst = self._seed_subst(pattern, hint.type)
        return ReturnSeed(
            subst, params_at_inferred(pattern, hint) & subst.keys())

    def candidate_arg_hints(
        self, func: FunctionInfo, n_args: int,
        lhs: SlotHint | TpyType | None,
    ) -> list[SlotHint | None] | None:
        """Per-arg ``expr_type_hint`` from one overload candidate + the LHS hint.

        Probe-time helper for overload pre-analysis: lets nested generic-call
        and record-ctor args see a hint on their first analysis pass, so the
        cache short-circuit at the top of ``_generic_candidate`` /
        ``_analyze_record_constructor`` doesn't lock in a hint-naive type that
        the post-selection retry can't refresh.

        Returns:
        - ``None`` when the candidate's return shape does NOT match ``lhs_hint``.
          Callers exclude these candidates from the LHS-matching count.
        - a list of length ``n_args`` when the candidate matches. Per-position
          entries may still be ``None`` when no useful hint can be derived
          (e.g. a generic candidate whose seed binds only return-type-only
          TPRefs, leaving every param's hint reduced via ``post_substitute_hint``
          to None). A generic candidate's entries come from its return seed
          (``ReturnSeed.arg_hint``, inferred where the seed is); a non-generic
          candidate's are its declared parameter types. The probe decides
          what they are to the arguments (``CallAnalyzer._probe_candidate_args``).

        This split lets ``CallAnalyzer._probe_candidate_args``
        distinguish "doesn't LHS-match" from "matches but has no useful per-arg
        hint" -- a conflation that would otherwise let a non-contributing
        LHS-matching candidate slip past the single-LHS-matching gate and
        leave the seed candidate's hint cached against a different winner.
        """
        lhs = SlotHint.of(lhs)
        if lhs is None:
            return None
        lhs_hint = lhs.type
        # Arity gate: skip candidates that can't actually accept ``n_args``
        # positional args. Otherwise an arity-mismatched-but-LHS-matching
        # candidate could be the sole contributor in the probe's
        # single-LHS-matching gate -- biasing arg analysis toward a
        # candidate that ``CallRanking.resolve`` will reject anyway.
        # Conservative direction: ``func.max_args`` includes keyword-only
        # params (it's ``len(self.params)``), while ``n_args`` is positional
        # only. The gate may over-admit a candidate with required keyword-
        # only params -- safe because ``CallRanking.resolve`` still catches it,
        # the probe just wastes work building a hint that ends up unused.
        if n_args > func.max_args or n_args < func.min_args:
            return None
        if func.type_params:
            seed = self.seed_subst_from_return_hint(func, lhs)
            if not seed.subst:
                return None
            return [seeded_arg_hint(
                        func.params, positional_param_index(func.params, i),
                        seed)
                    for i in range(n_args)]
        # Non-generic / substituted candidate. Gate on a structural match
        # between return type and LHS hint so we only bias toward LHS-aligned
        # overloads. Direction: ``lhs_hint`` is param-side, ``return_type`` is
        # arg-side -- asks "can the return fit into the LHS slot?". The
        # opposite direction is wrong because ``match_type_with_inference``
        # only unwraps ``Optional[T]`` on the param side, which would falsely
        # accept a candidate returning ``Optional[Foo]`` as matching
        # ``lhs_hint = Foo`` and bias arg analysis toward the wrong overload.
        if func.return_type is None:
            return None
        # Guard: when ``lhs_hint`` contains a ``TypeParamRef`` (e.g. the call
        # site is inside a generic function body whose return ``T`` is the
        # local's annotation), the matcher's param-side TPRef branch would
        # unconditionally bind-and-accept, falsely matching every candidate.
        # The generic branch above is defended via ``_is_useful_seed_binding``'s
        # TPRef filter; mirror the defense here for the non-generic branch.
        lhs_unwrapped = unwrap_qualifiers(lhs_hint)
        if contains_type_param(lhs_unwrapped):
            return None
        if not self.match_type_with_inference(
            lhs_unwrapped,
            unwrap_qualifiers(func.return_type),
            InferenceBindings(),
        ):
            return None
        out: list[SlotHint | None] = []
        for i in range(n_args):
            slot = positional_param_index(func.params, i)
            if slot is None:
                out.append(None)
                continue
            ptype = unwrap_ref_type(operand_param_type(func.params[slot]))
            # An ``Optional[T]`` param accepts a bare T arg, so the hint
            # exposes the inner T (``post_substitute_hint``'s shape).
            out.append(SlotHint.declared(_hint_shape(ptype)))
        return out

    def _inherits_protocol(self, concrete: TpyType, protocol: NominalType) -> bool:
        """Return True if `concrete` transitively implements a @dynamic protocol matching `protocol`.

        Decides whether arg-derived T should be kept (Covariant[T] handles the
        uplift) or replaced by the LHS-hint protocol T (structural-conform case
        that needs explicit heap wrapping). Same-named non-@dynamic protocols
        don't match -- only @dynamic protocols are relevant to the LHS-hint path.

        @native records are excluded: their C++ struct is hand-written and
        almost certainly does not inherit the codegen-emitted protocol base
        (see ``codegen_cpp.protocols.directly_implements_dynamic`` for the
        full reasoning). Routing through Adapter is the only safe lowering,
        so this helper must agree with codegen's branching to avoid sema
        keeping a native T that codegen would later refuse.
        """
        if not isinstance(concrete, NominalType) or not concrete.is_user_record:
            return False
        record_info = self.ctx.registry.get_record_for_type(concrete)
        if record_info is None or record_info.is_native:
            return False
        proto_info = protocol_info_of(protocol)
        return (proto_info is not None and proto_info.is_dynamic
                and is_subtype(record_info, proto_info))

    def match_generic_constructor(
        self, placed: list[tuple[TpyType, TpyType]]
    ) -> dict[str, TpyType] | None:
        """Try to match constructor params against arg types and infer type parameters.
        `placed` holds each argument's type with the parameter type its
        binding gives it.

        Returns dict of inferred type params (e.g., {"T": int32}) on success, None on failure.
        Supports protocol params like "NativeIterable[T]" which infer T from element type.

        Unlike match_type_with_inference, Ptr[TypeParam] params accept Ptr[readonly[X]] args,
        inferring T = readonly[X]. This lets Span(readonly_ptr, n) produce Span[readonly[T]]
        without needing an explicit type annotation. Function inference keeps the strict check
        to preserve helpful errors (e.g. "unsafe_store() requires a mutable pointer").
        """
        inferred = InferenceBindings()
        for pt, arg_type in placed:
            # For Ptr[TypeParam] constructor params, allow T = readonly[X] inference
            # from Ptr[readonly[X]] arguments. This is safe here (constructor context)
            # because the resulting type (e.g. Span[readonly[T]]) captures readonly-ness.
            if (isinstance(pt, PtrType)
                    and isinstance(pt.pointee, TypeParamRef)
                    and isinstance(arg_type, PtrType)
                    and arg_type.is_readonly
                    and not pt.is_readonly):
                name = pt.pointee.name
                pointee = arg_type.pointee  # ReadonlyType(X)
                if name in inferred:
                    if not self.types_match_for_inference(inferred[name], pointee):
                        return None
                else:
                    inferred[name] = pointee
                continue
            if not self.match_type_with_inference(pt, arg_type, inferred):
                return None
        return inferred

    def pending_list_matches_array(self, actual: PendingListType,
                                   expected: NominalType) -> bool:
        """Check if a pending list literal can match an Array type (including
        nested arrays). Where the slot step commits
        (`SemanticContext.slot_step_commits`) a literal element takes the
        Array's."""
        if actual.size != expected.type_args[1]:
            return False

        actual_elem = actual.element_type
        expected_elem = expected.type_args[0]

        if isinstance(actual_elem, PendingListType) and is_array(expected_elem):
            return self.pending_list_matches_array(actual_elem, expected_elem)

        if actual_elem == expected_elem:
            return True

        if isinstance(actual_elem, IntLiteralType) and is_integer_type(expected_elem):
            info = self.ctx.list_literal(actual.literal_id)
            if info and self.ctx.slot_step_commits():
                self.ctx.assert_slot_effect("a list literal's element type")
                info.coerced_element_type = expected_elem
            return True

        return False

    def declaring_class_params(self, method: FunctionInfo) -> set[str] | None:
        """The type params of the record declaring `method` -- the only
        class params a same-named method type param can shadow -- or None
        when the method names no declaring record."""
        if not method.owning_type_qname:
            return None
        owner = self.ctx.registry.find_record_by_qname(method.owning_type_qname)
        if owner is None:
            return None
        return set(owner.type_params or ())

    def method_param_renames(
        self, method: FunctionInfo, type_subst: dict[str, 'TpyType | int'],
        in_scope: Sequence[str] = (),
    ) -> dict[str, str]:
        """The method's own type params `substitute_method_type_params`
        renames under `type_subst`, old name -> new name. `in_scope` names
        the type params of the record the view is read from, which the
        method's own params must not capture either."""
        if not method.type_params:
            return {}
        class_params = self.declaring_class_params(method) or set()
        # Hygiene: a method's own type param named like a type param the
        # substitution brings in (`list.__contains__[U, ..]` viewed from
        # `class GL[U](list[U])`, whose class `T` maps to `GL`'s `U`) is
        # renamed, so a later substitution at the receiver's args (`U ->
        # float`) cannot capture it.
        brought_in: set[str] = set(in_scope)
        for k, v in type_subst.items():
            if isinstance(v, TpyType) and not (
                    isinstance(v, TypeParamRef) and v.name == k):
                brought_in |= type_param_names(v)
        renamed: dict[str, str] = {}
        if brought_in:
            taken = (set(type_subst) | brought_in | set(method.type_params)
                     | class_params)
            for tp in method.type_params:
                if (tp in brought_in and tp not in type_subst
                        and tp not in class_params):
                    i = 1
                    while f"{tp}_{i}" in taken:
                        i += 1
                    renamed[tp] = f"{tp}_{i}"
                    taken.add(renamed[tp])
        return renamed

    def substitute_property(
        self, prop: PropertyInfo, type_subst: dict[str, TpyType | int],
    ) -> PropertyInfo:
        """`prop` with `type_subst` applied to every accessor's signature."""
        if not type_subst:
            return prop
        return PropertyInfo(
            name=prop.name,
            accessors=[self.substitute_method_type_params(fi, type_subst)
                       for fi in prop.accessors],
        )

    def substitute_method_type_params(
        self, method: FunctionInfo, type_subst: dict[str, TpyType],
        in_scope: Sequence[str] = (),
    ) -> FunctionInfo:
        """Substitute type parameters in a method signature.

        Method's own type params (e.g. U on def transform[U]) are preserved
        as identity mappings (U -> TypeParamRef(U)).  This is needed because
        substitute_type_params raises SemanticError for unknown params, and
        method-level params aren't in the class substitution dict.
        `in_scope`: see `method_param_renames`.
        """
        class_params = (self.declaring_class_params(method)
                        if method.type_params else None) or set()
        renamed = self.method_param_renames(method, type_subst, in_scope)
        effective_subst = dict(type_subst)
        for tp in method.type_params:
            if tp in renamed:
                effective_subst[tp] = TypeParamRef(renamed[tp])
            elif tp not in effective_subst:
                effective_subst[tp] = TypeParamRef(tp)
        substituted_params = [
            dc_replace(p, type=self.substitute_type_params(p.type, effective_subst))
            for p in method.params
        ]
        substituted_return = self.callee_result(method, effective_subst)

        shadowed = {tp for tp in method.type_params
                    if tp in type_subst and tp in class_params}

        # Substitute type params in bounds
        substituted_bounds = {}
        if method.type_param_bounds:
            for param_name, bound in method.type_param_bounds.items():
                substituted_bounds[renamed.get(param_name, param_name)] = (
                    self.substitute_type_params(bound, effective_subst))

        view = FunctionInfo(
            name=method.name,
            params=substituted_params,
            return_type=substituted_return,
            is_noalloc=method.is_noalloc,
            declared_readonly=method.declared_readonly,
            readonly_causes=method.readonly_causes,
            auto_readonly_params_resolved=method.auto_readonly_params_resolved,
            # The stub's effect contract (`@pure` / `@transient`) is what MIR
            # admits a call on; a generic `min`/`max` instantiation without
            # it is "no contract", not pure.
            is_pure=method.is_pure,
            is_transient=method.is_transient,
            checks_signals=method.checks_signals,
            is_consuming=method.is_consuming,
            # Accessor identity is invariant under substitution; dropping
            # it left an inherited generic property's resolved fi
            # unrecognizable as a getter/setter.
            is_property_getter=method.is_property_getter,
            is_property_setter=method.is_property_setter,
            is_method=method.is_method,
            is_staticmethod=method.is_staticmethod,
            is_classmethod=method.is_classmethod,
            # is_async / is_generator are invariant under type-arg substitution.
            is_async=method.is_async,
            is_generator=method.is_generator,
            # Kept UNSUBSTITUTED by design: consumers classify the declared
            # return SHAPE (Own vs bare vs type-param) and read the
            # instantiated inner from the substituted return_type.
            async_inner_return=method.async_inner_return,
            is_builtin_function=method.is_builtin_function,
            # A class-shadowed param (`list.__ne__[T: Equatable]`) is the
            # class's, so the class substitution binds it (`T -> U`) and the
            # view has no longer to infer it; its bound stays on `root`,
            # which the class-bound check reads.
            type_params=[renamed.get(tp, tp) for tp in method.type_params
                         if tp not in shadowed],
            type_param_bounds={k: v for k, v in substituted_bounds.items()
                               if k not in shadowed},
            cpp_template=method.cpp_template,
            native_mutates=method.native_mutates,
            native_element_effect=method.native_element_effect,
            # The C++ return type is the binding's, not T's: without it a
            # generic `@native(cpp_return_type=...)` member loses the cast
            # its call needs.
            native_cpp_return_type=method.native_cpp_return_type,
            element_access=method.element_access,
            value_ptr_coercion=method.value_ptr_coercion,
            error_return_type=method.error_return_type,
            qualified_name=method.qualified_name,
            # Propagate so the substituted signature still names its ``**kw``
            # slot -- call-site kwargs packing resolves the pack by this name.
            kwarg_name=method.kwarg_name,
            # Needed at the call site to recognize the mutable half of an
            # @auto_readonly pair, whose receiver demotion is conditional on
            # whether the call result is actually mutated.
            is_auto_readonly_mutable_clone=method.is_auto_readonly_mutable_clone,
            # The defining-record identity is invariant under type-arg
            # substitution; codegen needs it to name a generic method's coro
            # struct after the base (e.g. __coro_Box_fetch) rather than the
            # subclass when the method is inherited.
            owning_type_qname=method.owning_type_qname,
            canonical_fi=method.root,
        )
        return self.bind_substituted(view, method, effective_subst)

    def binding_owner(self, root: FunctionInfo,
                      class_args: Mapping[str, TpyType | int]
                      ) -> TpyType | None:
        """The record declaring `root` at `class_args`, as written
        (`CallBinding.owner`); None for a callee no record declares."""
        if not root.owning_type_qname:
            return None
        record = self.ctx.registry.find_record_by_qname(root.owning_type_qname)
        return self.record_at(record, class_args) if record is not None else None

    def record_at(self, record: 'RecordInfo',
                  class_args: Mapping[str, TpyType | int]) -> TpyType:
        """`record` at `class_args`, a parameter they do not bind kept."""
        pattern = self.record_pattern(record)
        if not record.type_params:
            return pattern
        return self.substitute_type_params(pattern, {
            tp: class_args.get(tp, TypeParamRef(tp))
            for tp in record.type_params})

    def declared_class_args(self, root: FunctionInfo,
                            subst: Mapping[str, TpyType | int]
                            ) -> dict[str, TpyType | int]:
        """The entries of `subst` a binding of `root` names as class
        arguments: the declaring record's own params, none of `root`'s own
        type params. A subclass receiver's substitution (`Child[str]`
        reading `Base.__init__`) brings params the declaring record does
        not have."""
        declaring = self.declaring_class_params(root)
        own = set(root.type_params) - (declaring or set())
        return {k: v for k, v in subst.items()
                if k not in own and (declaring is None or k in declaring)}

    def compose_binding(self, method: FunctionInfo,
                        subst: Mapping[str, TpyType | int]
                        ) -> 'tuple[dict[str, TpyType | int], dict[str, TpyType | int], tuple[tuple[int, TpyType], ...]]':
        """The class and function arguments of `method.root` that a view
        of `method` substituted by `subst` binds, and its refinements:
        `method`'s own binding (identity where it has none) followed by
        `subst`."""
        root = method.root
        declaring = self.declaring_class_params(root)
        class_params = declaring or set()
        fn_names = {tp for tp in root.type_params if tp not in class_params}
        prior = method.call_binding

        def then(v: TpyType | int) -> TpyType | int:
            if not isinstance(v, TpyType):
                return v
            if isinstance(v, TypeParamRef) and isinstance(subst.get(v.name), int):
                # A type argument takes an integer binder's value, as an
                # `Array[T, N]` extent does; a type position keeps `N`.
                return subst[v.name]
            return self.substitute_type_params(
                v, total_subst(v, subst))

        if prior is None:
            fn_args = {k: v for k, v in subst.items() if k in fn_names}
            return self.declared_class_args(root, subst), fn_args, ()
        class_args = {k: then(v) for k, v in prior.class_args.items()}
        fn_args = {k: then(v) for k, v in prior.fn_args.items()}
        for k, v in subst.items():
            if k in class_args or k in fn_args:
                continue
            if k in fn_names:
                fn_args[k] = v
            elif k in class_params:
                class_args[k] = v
        refined = tuple((i, then(t)) for i, t in prior.refined)
        return class_args, fn_args, refined  # type: ignore[return-value]

    def bind_substituted(self, view: FunctionInfo, method: FunctionInfo,
                         subst: Mapping[str, TpyType | int]) -> FunctionInfo:
        """`bind_view` for `view`, `method` substituted by `subst`."""
        class_args, fn_args, refined = self.compose_binding(method, subst)
        # The view's parameters keep a literal argument's marker for the
        # coercion of its argument; the binding is the call's type
        # arguments, as the call instantiates them.
        def settle(m: dict[str, TpyType | int]) -> dict[str, TpyType | int]:
            return {k: resolve_inferred_type_arg(
                v, self.ctx.default_int_for_literal) for k, v in m.items()}
        class_args, fn_args = settle(class_args), settle(fn_args)
        owner = self.binding_owner(method.root, class_args)
        prior = method.call_binding
        if owner is None and prior is not None and prior.owner is not None:
            # No record declares the root (a protocol requirement): the
            # owner its view was bound at, substituted alike.
            owner = self.substitute_type_params(
                prior.owner, total_subst(prior.owner, subst))
        return bind_view(view, method.root, owner, class_args, fn_args, refined)

    def bind_inherited_method(
        self, method: FunctionInfo, receiver: NominalType,
    ) -> 'tuple[NominalType, FunctionInfo]':
        """Resolve a method fetched via the parent-walk
        (`get_method_overloads_with_parents`, which does not substitute type
        args) to its MRO-bound owner and signature at `receiver`.

        The bound owner (e.g. `Box[int32]` for a `Box[T]` method inherited by a
        concrete subclass) supplies the concrete args codegen needs to name the
        base's templated coro struct, and substituting the signature gives the
        await/with/for bind variable the concrete element type instead of the
        base's unbound `T`. Returns the bound owner plus the signature
        substituted with that binding (unchanged when the owner has no args).
        """
        owner = coro_struct_owner(
            method.owning_type_qname, receiver, self.ctx.registry)
        subst = self.build_type_substitution(owner)
        if subst:
            method = self.substitute_method_type_params(method, subst)
        return owner, method

    def member_class_subst(self, method: FunctionInfo, receiver: TpyType
                           ) -> dict[str, TpyType | int]:
        """The substitution of the class declaring `method` that a call of
        it on a `receiver` names (an inherited method's at the receiver's
        instantiation of its declaring base)."""
        bare = unwrap_readonly(unwrap_own(unwrap_ref_type(receiver)))
        if not isinstance(bare, NominalType):
            return {}
        return self.build_type_substitution(coro_struct_owner(
            method.owning_type_qname, bare, self.ctx.registry))

    def inherits_in_cpp(self, child: TpyType, base: TpyType) -> bool:
        """`dyn_erasure.inherits_in_cpp` in this module's registry: the
        `inherits` a callable fit (`callable_fits`) takes."""
        return inherits_in_cpp(child, base, self.ctx.registry)

    def receiver_dunder(self, typ: TpyType, name: str, is_readonly: bool,
                        is_consuming: bool | None = None,
                        ) -> FunctionInfo | None:
        """The variant of dunder `name` (inherited ones included) that a
        call no node spells -- `h.f` through `__deref__`, `for x in b`
        through `__iter__` -- runs on a `typ` receiver of this readonly
        (and consuming) kind, ranked as the explicit `b.name()` is, as
        declared; None when `typ` has none."""
        record_info = self.ctx.registry.get_record_for_type(typ)
        if not record_info:
            return None
        overloads = self.ctx.registry.get_method_overloads_with_parents(
            record_info, name)
        if not overloads:
            return None
        return call_ranking(self.ctx, self.protocols, self,
                            self.compat).resolve(
            overloads, [], is_readonly_receiver=is_readonly,
            is_consuming_receiver=is_consuming)

    def deref_method(self, typ: TpyType,
                     is_readonly: bool = False) -> FunctionInfo | None:
        """The `__deref__` a hop through `typ` runs (`receiver_dunder`)."""
        return self.receiver_dunder(typ, "__deref__", is_readonly)

    def get_deref_target_type(self, typ: TpyType, is_readonly: bool = False) -> TpyType | None:
        """If typ has __deref__(), return resolved return type. Else None."""
        method = self.deref_method(typ, is_readonly)
        if method is None:
            return None
        if isinstance(typ, NominalType):
            _, method = self.bind_inherited_method(method, typ)
        else:
            type_subst = self.build_type_substitution(typ)
            if type_subst:
                method = self.substitute_method_type_params(method, type_subst)
        return unwrap_ref_type(method.return_type)

    def get_deref_coercion_target(self, typ: TpyType) -> TpyType | None:
        """Get the deref target for coercion purposes.

        Like get_deref_target_type() but excludes Ptr[readonly[T]] -- record params
        are T& (mutable ref) but deref_check(const T*) returns const T&.

        Note: does not pass is_readonly because ReadonlyType is already stripped
        from the actual type before this is called (by check_type_compatible).
        For user types with @auto_readonly __deref__, this means the mutable
        overload is selected. This is correct for value types (copies) and
        returns, but could be wrong for non-value deref targets in assignment
        context. Low risk in practice since user deref types typically return
        value types.
        """
        if is_readonly_ptr(typ):
            return None
        return self.get_deref_target_type(typ)
