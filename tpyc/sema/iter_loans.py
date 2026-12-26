"""The iteration loan: what a loop or a comprehension borrows while it runs.

An iteration hands out references into the storage it walks, so a mutation of
that storage while the iteration is live may invalidate them. Every iterating
construct -- the sync for-each, `async for`, a list / set / dict comprehension
-- files its loan through `register_iteration_loans`, so the invalidation
question has one answer whatever spells the loop.

It also owns the call-operand questions a borrow off a call result asks
(`is_dangling_temporary_arg`, `temp_arg_kept_alive`, `hold_whole`), shared
with the call-result binding (`register_call_result_borrow` in
`statements.py`).
"""

from __future__ import annotations

from dataclasses import replace
from enum import Enum
from typing import TYPE_CHECKING, Callable, Iterable, NamedTuple, Union

from tpyc import modules as builtin_modules
from .. import qnames

from ..parse import (
    ResultForm,
    TpyBoolLiteral, TpyBytesLiteral, TpyCall, TpyCallLike, TpyCoerce, TpyExpr,
    TpyFieldAccess, TpyFloatLiteral, TpyFunction,
    TpyDictComprehension, TpyGeneratorExpression, TpyIfExpr, TpyIntLiteral,
    TpyLambda, TpyListComprehension, TpyMethodCall, TpyName, TpyNoneLiteral,
    TpySetComprehension, TpyStrLiteral, TpySubscript, TpyTupleLiteral,
    TpyVarargPack,
    is_property_getter_read,
)
from ..parse.nodes import walk_expr_tree
from ..storage_trace import StepKind
from ..coercions import OperandStorage
from ..type_def_registry import (get_type_def, is_borrowing_view_type,
                                 is_enum_type, is_iterator_adapter, is_range,
                                 iter_view_overloads, protocol_info_of)
from ..typesys import (is_binding,
    contains_reference_type, ConcreteGenType, FunctionInfo, GenExprType,
    ListRepeatType, LoopHow, LoopSteps, NominalType, peel_slot,
    PendingDictType, PendingListType, ReadonlyType, PendingSetType, RecordInfo,
    TpyType, TupleType, TypeParamRef, make_dict,
    make_list, make_set, yield_uses_borrow_slot,
    is_callable_type, is_dyn_protocol, is_fn_type, is_protocol_type,
    param_takes_ownership,
    type_param_names,
    OwnType, contains_type_param, unwrap_own, unwrap_readonly, unwrap_ref_type,
    unwrap_send_sync,
)
from ..value_category import (
    protocol_binding, pointee_step,
    OriginKind, call_operands, held_type, frame_factory_callee, frame_receiver_temp,
    frame_param_lends, is_rvalue_source,
    frame_temp_arg_source, head_kept_argument, may_hold_pointer,
    param_type_can_lend,
    peel_coerce, instantiated_slot,
    iterator_source_callee, origin, origin_shared, owning_arg, OwningArg,
)
from ..modules.type_resolution import owning_element_slot
from .call_lends import (
    CalleeFact, MayLend, borrowing_ctor_arg, call_callee, call_lend_sources,
    callee_lend_fact, coercion_reads_operand, frame_operand_keys,
    fresh_receiver_root, peel_reading_coercions, slot_can_lend, TempLend,
)
from ..holders import Holder, IterHolder
from .context import BorrowKind, LoanInfo, element_index_key
from .elem_paths import ElemPath, declared_lent_paths
from .storage_walk import (Leaf, LeafKind, LoanKey, MarkRequest, StorageKey,
                           call_loans, leaf_is_temporary, leaves, loan_key,
                           mark_roots, receiver_leaves)
from .receiver_calls import (
    check_implicit_readonly_receiver, implicit_call_mutates_receiver,
    check_receiver_call_loans, credit_implicit_receiver_call,
    receiver_is_readonly,
)
from .protocols import ProtocolChecker, protocol_is_const, runs_as_step_member
from .overloads import OverloadAmbiguityError
from .scope_tracker import lend_places

if TYPE_CHECKING:
    from .context import BorrowTracker, SemanticContext
    from ..typesys import TypeRegistry


class IterElementSource(Enum):
    """What the elements an iteration of a value hands out live in -- the
    one classification the `for` statement (its loop variable's lifetime)
    and a borrow-declared callee's element-of parameter (whether its result
    can outlive the call) both read.

    `HANDLE`: the value IS an iterator (a `__next__` record, a generator
    frame, the `Iterator` protocol): what it hands out lives as long as the
    handle and what the handle borrows. `CONTAINER`: a native iterable whose
    iterator points into its storage. `FRESH_ITERATOR`: a user class whose
    `__iter__` builds a separate iterator, which may own what it hands out.
    `PROTOCOL`: the `Iterable` protocol, whose concrete type decides.
    `OTHER`: anything else."""
    HANDLE = "handle"
    CONTAINER = "container"
    FRESH_ITERATOR = "fresh_iterator"
    PROTOCOL = "protocol"
    OTHER = "other"


def _declares_element_cursor(t: 'TpyType', registry: 'TypeRegistry') -> bool:
    """The type's stub declares a storage member iteration steps through one
    element at a time (`NativeMembers.cursor`): an element-owning container
    or a view over one, whose elements outlive any one step -- or a record
    whose readonly `__iter__` hands out a borrowing VIEW of its own storage
    (`ArrayList`'s `SpanIter`). A literal whose storage is not decided yet
    is the container the source wrote."""
    if isinstance(t, PendingListType):
        t = make_list(t.element_type)
    elif isinstance(t, PendingSetType):
        t = make_set(t.element_type)
    elif isinstance(t, PendingDictType):
        t = make_dict(t.key_type, t.value_type)
    if not isinstance(t, NominalType):
        return False
    td = get_type_def(t.qualified_name())
    members = td.native_members if td is not None else None
    if members is not None:
        return members.cursor
    record = registry.get_record_for_type(t)
    return record is not None and any(
        m.declared_readonly for m in iter_view_overloads(record))


def iter_element_source(iterable_type: 'TpyType | None',
                        registry: 'TypeRegistry') -> IterElementSource:
    """Classify what an iteration of a value of `iterable_type` hands out
    (see `IterElementSource`)."""
    if iterable_type is None:
        return IterElementSource.OTHER
    t = unwrap_readonly(unwrap_ref_type(iterable_type))
    if (builtin_modules.get_error_return_next_element_type(
            t, registry=registry) is not None
            or (is_protocol_type(t)
                and t.qualified_name() == qnames.ITERATOR)):
        return IterElementSource.HANDLE
    if is_protocol_type(t) and t.qualified_name() == qnames.ITERABLE:
        return IterElementSource.PROTOCOL
    if builtin_modules.get_iter_element_type(t, registry=registry) is not None:
        return (IterElementSource.CONTAINER
                if _declares_element_cursor(t, registry)
                else IterElementSource.FRESH_ITERATOR)
    return IterElementSource.OTHER


def iteration_runs_code(ctx: 'SemanticContext', iterable: TpyExpr | None,
                        iterable_type: 'TpyType | None') -> bool:
    """Whether a step of iterating `iterable` (of `iterable_type`) may run
    TPy code -- a generator's or a generator expression's body, a user
    `__iter__` / `__next__`, a callable a runtime combinator applies --
    which, like a call, may rebind what a `global` or `nonlocal` reaches. A
    native container, view or range, and a runtime combinator over those,
    step in runtime code only; a protocol, which any of them may stand
    for, runs code. Iteration sites record it through
    `record_iteration_pull`."""
    if iterable_type is None:
        return True
    t = unwrap_readonly(unwrap_own(unwrap_ref_type(iterable_type)))
    if isinstance(t, NominalType) and not t.is_protocol:
        # A record's own `__iter__` / `__next__` is TPy code even when it
        # hands out a view of its storage.
        return user_record(ctx, t) is not None
    if iter_element_source(t, ctx.registry) is IterElementSource.CONTAINER:
        return False
    call = iterable.expr if isinstance(iterable, TpyCoerce) else iterable
    if isinstance(call, (TpyCall, TpyMethodCall)):
        fi = call.resolved_function_info
        if fi is not None and fi.cpp_template is not None:
            operands = list(call.args) + list(call.kwargs.values())
            if isinstance(call, TpyMethodCall):
                operands.append(call.obj)
            return any(_operand_runs_code(ctx, a) for a in operands)
    return True


def record_iteration_pull(ctx: 'SemanticContext', iterable: TpyExpr,
                          iterable_type: 'TpyType | None') -> bool:
    """Decide whether pulling `iterable` runs TPy code
    (`iteration_runs_code`) and stamp it on the source
    (`TpyExpr.pull_runs_code`), the one place every call-recognizer reads
    it from; returns the answer."""
    iterable.pull_runs_code = iteration_runs_code(ctx, iterable, iterable_type)
    return iterable.pull_runs_code


def _operand_runs_code(ctx: 'SemanticContext', operand: TpyExpr) -> bool:
    """Whether a runtime combinator's operand makes its steps run TPy code:
    a callable it applies, or an iterable whose steps do."""
    t = ctx.get_expr_type(operand)
    if t is None:
        return True
    bare = unwrap_readonly(unwrap_own(unwrap_ref_type(t)))
    if is_callable_type(bare) or is_fn_type(bare):
        return True
    if builtin_modules.get_iterable_element_type(
            bare, registry=ctx.registry) is None:
        return False
    return iteration_runs_code(ctx, operand, t)


def _is_user_code(fi: FunctionInfo) -> bool:
    return not is_binding(fi)


def user_record(ctx: 'SemanticContext', t: TpyType) -> RecordInfo | None:
    """The non-native user record `t` names, or None."""
    if not isinstance(t, NominalType) or t.is_protocol:
        return None
    rec = ctx.registry.get_record_for_type(t)
    return rec if rec is not None and not rec.is_native else None


def declared_class(t: NominalType, record: RecordInfo) -> NominalType:
    """The class `record` (of type `t`) as its declaration spells it: its
    type parameters unsubstituted."""
    if not record.type_params:
        return t
    return replace(t, type_args=tuple(TypeParamRef(p)
                                      for p in record.type_params))


class StepProducer(NamedTuple):
    """The user code a step of iterating a value runs (`step_producer`) and
    the step it DECLARES: its entry of the declared-step fact
    (`ProtocolChecker.declared_steps`), `Own` markers kept, type parameters
    unsubstituted; `step` is None when no declaration says (a record
    inheriting a native container's iteration)."""
    step: TpyType | None


def step_producer(ctx: 'SemanticContext', iterable: TpyExpr | None,
                  iterable_type: 'TpyType | None') -> StepProducer | None:
    """The user code that produces a step of iterating `iterable` (of
    `iterable_type`): a non-native user record whose own or inherited
    `__iter__` is user code, or -- for a call iterable -- a generator
    factory. None for anything else: a native container, view or
    combinator, a protocol. The declared step is the first entry of what
    the gated `__iter__` -- the first one iteration runs
    (`runs_as_step_member`) -- produces (`ProtocolChecker.iter_return_steps`)
    at the class declaration, or of the generator's declared return
    (`ProtocolChecker.declared_steps`)."""
    t = (unwrap_readonly(unwrap_own(unwrap_ref_type(iterable_type)))
         if iterable_type is not None else None)
    rec = user_record(ctx, t) if t is not None else None
    if rec is not None:
        assert isinstance(t, NominalType)
        found = ctx.registry.mro_method_definer(rec, "__iter__")
        if found is None:
            return StepProducer(None)
        # The declaring class's own declaration: a subclass binding an
        # inherited `__iter__`'s `T` does not close its step.
        owner_t, owner = (t, found[1]) if found[0] is None else found
        iter_fi = next((fi for fi in owner.get_method_overloads("__iter__")
                        if runs_as_step_member(fi)), None)
        if iter_fi is None or not _is_user_code(iter_fi):
            return StepProducer(None)
        assert isinstance(owner_t, NominalType)
        ret = iter_fi.return_type
        if ret is None:
            return StepProducer(None)
        steps = _protocols(ctx).iter_return_steps(
            declared_class(owner_t, owner), ret)
        return StepProducer(steps[0] if steps else None)
    call = iterable.expr if isinstance(iterable, TpyCoerce) else iterable
    if isinstance(call, (TpyCall, TpyMethodCall)):
        fi = call.resolved_function_info
        if fi is not None and frame_factory_callee(fi):
            ret = fi.root.return_type
            if ret is None:
                return StepProducer(None)
            steps = _protocols(ctx).declared_steps(ret)
            return StepProducer(steps[0] if steps else None)
    return None


def _protocols(ctx: 'SemanticContext') -> ProtocolChecker:
    protocols = ctx.protocols
    assert protocols is not None
    return protocols


def _user_step(ctx: 'SemanticContext', iterable: TpyExpr | None,
               iterable_type: 'TpyType | None'
               ) -> tuple[StepProducer | None, frozenset[ElemPath]]:
    """`step_producer` and its lent leaves (`user_step_lends`): those its
    declared step does not mark `Own` (`declared_lent_paths`), an open type
    parameter's included, which lends at every instantiation as its
    concrete twin's does."""
    producer = step_producer(ctx, iterable, iterable_type)
    if producer is None or producer.step is None:
        return producer, frozenset()
    return producer, declared_lent_paths(producer.step)


def user_step_lends(ctx: 'SemanticContext', iterable: TpyExpr | None,
                    iterable_type: 'TpyType | None' = None
                    ) -> frozenset[ElemPath]:
    """The leaves of a step that user code (`step_producer`) lends rather
    than hands over: its declared step leaf is a reference not marked
    `Own` that names no open type parameter. An owning element slot copies
    each such leaf even when no named storage backs it (a global, a `Ptr`
    target, the receiver's fields).

    Invariant: it reads declared signatures and the MRO only -- never a
    body fact -- so the verdict does not depend on whether the producer is
    defined above or below its use.
    `iterable_type` defaults to `iterable`'s; with no `iterable` only the
    type answers (a generator is recognized by its call)."""
    if iterable_type is None and iterable is not None:
        iterable_type = ctx.get_expr_type(iterable)
    return _user_step(ctx, iterable, iterable_type)[1]


def handle_owns_elements(ctx: 'SemanticContext', expr: TpyExpr | None,
                         t: 'TpyType | None') -> bool:
    """Whether owning a handle `expr` (of type `t`) owns the elements it
    hands out: true unless its step comes from user code with lent leaves
    (`user_step_lends`). Native types are never reclassified."""
    return not user_step_lends(ctx, expr, t)


def _yield_elem_sources(fi: FunctionInfo,
                        srcs_by_idx: dict[int, list[StorageKey]]
                        ) -> list[list[StorageKey]] | None:
    """Per tuple element of an iterator-returning callee's yield, the storage
    roots it lends from -- read off the GENERIC signature: an element spelled
    by a type param comes from the parameter(s) whose type mentions that
    param (`zip`: `Iterable[T1], Iterable[T2] -> Iterator[tuple[T1, T2]]`);
    a value element spelled without one (`enumerate`'s index) comes from
    nothing, and a reference element spelled without one keeps the
    whole-variable attribution. None when the yield is not a tuple or names
    no source at all, so the caller keeps the whole-variable attribution."""
    root = fi.root
    ret = unwrap_ref_type(unwrap_readonly(root.return_type))
    args = getattr(ret, "type_args", None)
    if not args or not isinstance(args[0], TupleType):
        return None
    every = [src for srcs in srcs_by_idx.values() for src in srcs]
    out: list[list[StorageKey]] = []
    named = False
    for et in args[0].element_types:
        names = type_param_names(et)
        srcs = [src for idx in _elem_param_indices(root, et)
                if idx in srcs_by_idx for src in srcs_by_idx[idx]]
        if names and not srcs and not et.is_value_type():
            # A reference element whose type param names no retained
            # argument: the whole-variable attribution, as if unnamed.
            srcs = every
        elif not names and not et.is_value_type():
            srcs = every
        named = named or bool(srcs) and srcs is not every
        out.append(srcs)
    return out if named else None


def _binds_reference(call: TpyExpr, root: FunctionInfo,
                     et: TypeParamRef) -> bool:
    """Call `call` binds its callee's type parameter `et` to a bare
    reference type: no `Own`, so a step of it lends."""
    targs = getattr(call, "inferred_type_args", None)
    if not targs or et.name not in root.type_params:
        return False
    bound = targs[root.type_params.index(et.name)]
    return (isinstance(bound, TpyType) and not isinstance(bound, OwnType)
            and not contains_type_param(bound)
            and not unwrap_ref_type(unwrap_readonly(bound)).is_value_type())


def _elem_param_indices(root: FunctionInfo, et: TpyType) -> list[int]:
    """The parameters of a callee's generic signature whose type mentions a
    type param spelling yield element `et` -- where that element comes from."""
    names = type_param_names(et)
    if not names:
        return []
    return [idx for idx, p in enumerate(root.params)
            if names & type_param_names(p.type)]


class UnnamedLend(Enum):
    """A provenance leaf whose step user code lends from storage no name
    at the iteration reaches (a global, a `Ptr` target, the receiver's
    fields): `user_step_lends` says the leaf is lent, the walk names
    nothing it is lent from. UNKNOWN is never a StorageKey: it says THAT a
    leaf is lent, not where, so a reader that files loans asserts against
    it."""
    UNKNOWN = "unknown"


# Per element of an iteration's yield, the named storage the element is a
# reference into: a flat root list for a whole element, `UnnamedLend.UNKNOWN`
# for one user code lends from storage nothing names, or one entry per
# element of a tuple yield.
ElemProvenance = Union[list[StorageKey], UnnamedLend,
                       tuple["ElemProvenance", ...]]


def _flat_provenance(prov: ElemProvenance
                     ) -> list[StorageKey | UnnamedLend]:
    """Every leaf's lenders, flattened."""
    if isinstance(prov, tuple):
        return [root for p in prov for root in _flat_provenance(p)]
    if isinstance(prov, UnnamedLend):
        return [prov]
    return prov


def _merge_provenance(a: ElemProvenance,
                      b: ElemProvenance) -> ElemProvenance:
    """Per leaf, what either of two sources lends (a select's arms)."""
    if (isinstance(a, tuple) and isinstance(b, tuple)
            and len(a) == len(b)):
        return tuple(_merge_provenance(x, y) for x, y in zip(a, b))
    fa, fb = _flat_provenance(a), _flat_provenance(b)
    if not fa or not fb:
        return a if fa else b
    if UnnamedLend.UNKNOWN in fa or UnnamedLend.UNKNOWN in fb:
        return UnnamedLend.UNKNOWN
    return [k for k in [*fa, *fb] if isinstance(k, StorageKey)]


def _iterates_type_param(param_type: TpyType, et: TpyType) -> bool:
    """Whether a parameter is an iterable whose ELEMENT is the bare type
    param `et` (`Iterable[T1]` against `T1`), so the yield element is exactly
    what iterating the argument yields and its structure carries over."""
    p = unwrap_ref_type(unwrap_readonly(param_type))
    args = getattr(p, "type_args", None)
    return bool(args) and is_protocol_type(p) and args[0] == et


def iteration_elem_provenance(ctx: SemanticContext,
                              iterable: TpyExpr) -> ElemProvenance:
    """Per element of what iterating `iterable` yields, the named storage it
    points into. Strict about the callee's generic signature: a type-param
    element comes only from the operands whose parameter mentions that
    param (and the receiver), so `zip(ns, [C(5)])` blames nothing for its
    `C`; an element spelled without one keeps whole-call attribution. A
    leaf user code lends (`user_step_lends`) that no named storage backs is
    UNKNOWN."""
    storage = iterated_storage(ctx, iterable)
    fi = storage.callee
    if fi is None:
        roots: ElemProvenance = [key.root_key for key, _ in storage.loans]
        return roots or _unnamed_provenance(ctx, iterable)
    by_idx = _sources_by_idx(storage.operands)
    every = [src for op in storage.operands for src in op.sources]
    return _callee_provenance(ctx, iterable, fi, by_idx, every)


def _unnamed_provenance(ctx: SemanticContext,
                        iterable: TpyExpr) -> ElemProvenance:
    """What iterating `iterable` lends that no named storage backs: the
    leaves user code lends, UNKNOWN; either arm of a select, per leaf; what
    a call's open-`T` yield forwards from an operand (`zip(ns, View())`,
    `passthru(View())`)."""
    if isinstance(iterable, TpyIfExpr):
        return _merge_provenance(
            iteration_elem_provenance(ctx, iterable.then_expr),
            iteration_elem_provenance(ctx, iterable.else_expr))
    producer, leaves = _user_step(ctx, iterable, ctx.get_expr_type(iterable))
    if producer is not None and leaves:
        return _unknown_leaves(producer.step, leaves)
    call = iterable.expr if isinstance(iterable, TpyCoerce) else iterable
    fi = call_callee(call)
    if fi is None:
        return []
    return _callee_provenance(ctx, call, fi, {}, [])


def _unknown_leaves(step: TpyType | None, leaves: frozenset[ElemPath],
                    prefix: ElemPath = ()) -> ElemProvenance:
    """`step`'s provenance with each of `leaves` UNKNOWN, every other leaf
    lending nothing."""
    if prefix in leaves:
        return UnnamedLend.UNKNOWN
    s = unwrap_ref_type(unwrap_readonly(step)) if step is not None else None
    if isinstance(s, TupleType):
        return tuple(_unknown_leaves(et, leaves, prefix + (i,))
                     for i, et in enumerate(s.element_types))
    return []


def _callee_provenance(ctx: SemanticContext, call: TpyExpr,
                       fi: FunctionInfo, by_idx: dict[int, _BorrowedOperand],
                       every: list[StorageKey]) -> ElemProvenance:
    """`iteration_elem_provenance` of a call iterable to `fi`, whose lending
    operands are `by_idx` (`every`: all their roots). A closed leaf a
    user-code producer (`step_producer`) lends that nothing named backs is
    UNKNOWN; an open-`T` leaf takes what its operand lends, named or not,
    as the signature says (`Iterator[T]` lends; `Iterator[Own[T]]` hands
    over)."""
    producer, leaves = _user_step(ctx, call, ctx.get_expr_type(call))
    root = fi.root
    ret = unwrap_ref_type(unwrap_readonly(root.return_type))
    args = getattr(ret, "type_args", None)
    if not args or not is_protocol_type(ret):
        # A view or container result (`d.items()`, a borrowed `list[C]`):
        # its signature does not spell the yield, so the whole call lends.
        if every or producer is None or not leaves:
            return every
        return _unknown_leaves(producer.step, leaves)
    ops = call_operands(call)
    args_by_idx = dict(ops.indexed()) if ops is not None else {}

    def elem(et: TpyType, path: ElemPath) -> ElemProvenance:
        if isinstance(et, TupleType):
            return tuple(elem(e, path + (i,))
                         for i, e in enumerate(et.element_types))
        if not type_param_names(et):
            return UnnamedLend.UNKNOWN if not every and path in leaves else every
        idxs = [i for i in _elem_param_indices(root, et) if i in by_idx]
        if -1 in by_idx:
            idxs.append(-1)
        if (isinstance(et, TypeParamRef) and len(idxs) == 1 and idxs[0] >= 0
                and _iterates_type_param(root.params[idxs[0]].type, et)):
            op = by_idx[idxs[0]]
            if not op.sources:
                unnamed = _unnamed_provenance(ctx, op.arg)
                if _flat_provenance(unnamed):
                    return unnamed
            # Only a nested lending call has a yield structure of its own; a
            # named operand's roots are already `sources`, deep chains included.
            lend = callee_lend_fact(op.arg, ctx.registry)
            if lend.kind is CalleeFact.UNRESOLVED or lend.fresh:
                return op.sources
            return iteration_elem_provenance(ctx, op.arg)
        lent = [src for i in idxs for src in by_idx[i].sources]
        if lent or not isinstance(et, TypeParamRef):
            return lent
        # An operand naming no storage still hands over what it lends
        # (`zip(ns, View())`, `passthru(View())`).
        for i in _elem_param_indices(root, et):
            if (i not in by_idx and i in args_by_idx
                    and _iterates_type_param(root.params[i].type, et)):
                unnamed = _unnamed_provenance(ctx, args_by_idx[i])
                if _flat_provenance(unnamed):
                    return unnamed
        # A step parameter the call binds to a bare reference type is a
        # lend (`Iterator[U]` at `U = P`; `U = Own[P]` hands over): what
        # the operands lend, or a lend from storage nothing names.
        if _binds_reference(call, root, et):
            return every or UnnamedLend.UNKNOWN
        return lent

    return elem(args[0], ())


def iteration_lend_pending(ctx: SemanticContext, iterable: TpyExpr) -> bool:
    """Whether what `iterable` lends still waits on a callee whose body is
    not analyzed yet (a generator defined below its use), so a provenance
    verdict taken now would depend on definition order."""
    return any(r.assumed for r in lend_places(ctx, iterable))


def iteration_copied_leaves(ctx: SemanticContext, iterable: TpyExpr,
                            elem_type: TpyType) -> list[TpyType]:
    """The reference-typed leaves of `elem_type` that materializing
    `iterable` into owned storage copies out of storage it lends from --
    the copies CPython's shallow `list(...)` would alias instead; empty
    when it copies none. Per tuple element: `zip(ns, cs)`'s `int` half
    lends from `ns` but copies no reference, its `C` half lends from
    `cs`."""
    def copied(t: TpyType, prov: ElemProvenance) -> list[TpyType]:
        bare = unwrap_ref_type(unwrap_readonly(t))
        if (isinstance(prov, tuple) and isinstance(bare, TupleType)
                and len(prov) == len(bare.element_types)):
            return [leaf for e, p in zip(bare.element_types, prov)
                    for leaf in copied(e, p)]
        return ([t] if _flat_provenance(prov) and contains_reference_type(t)
                else [])

    return copied(elem_type, iteration_elem_provenance(ctx, iterable))


def is_dangling_temporary_arg(ctx: SemanticContext, expr: TpyExpr) -> bool:
    """Whether argument `expr` is a temporary that dies with its statement:
    a value its statement creates, by its value-category origin (`origin`)
    -- a call's or an operator's result, a container literal or
    comprehension (`[x] * n` too), an f-string, a member of one. A fresh
    argument lives for the statement that evaluates it, whatever its
    parameter. A scalar, str or bytes literal is static storage; names and
    fields of existing storage have addresses."""
    if pointee_step(ctx, expr):
        # A DEREF / member step through a pointer names the pointee's
        # storage, not the dying pointer value.
        return False
    if isinstance(expr, TpyCoerce) and coercion_reads_operand(expr):
        return is_dangling_temporary_arg(ctx, expr.expr)
    # A borrowing constructor lends its argument, so its temporariness
    # follows the arg: StrView("lit") / Ptr(name) wrap stable storage and do
    # not dangle, while StrView(make()) does.
    arg = borrowing_ctor_arg(expr)
    if arg is not None:
        return is_dangling_temporary_arg(ctx, arg)
    if isinstance(expr, TpyIfExpr):
        return (is_dangling_temporary_arg(ctx, expr.then_expr)
                or is_dangling_temporary_arg(ctx, expr.else_expr))
    if isinstance(expr, _STATIC_LITERALS + (TpyVarargPack,)):
        # A `*args` pack's array is a local its statement declares before it.
        return False
    if any(leaf.kind is not OriginKind.SHARED for leaf in origin(ctx, expr)):
        return True
    # A value element read off a fresh container (`mk()[0]` of a
    # `list[str]`) is that container's storage, which dies with it -- not
    # one a walrus names (`(t := mk())[0]`), whose target holds it.
    if any(leaf_is_temporary(leaf) and _leaf_in_value_element(leaf, ctx)
           and not any(step.kind is StepKind.WALRUS for step in leaf.path)
           for leaf in leaves(expr, TempLend(ctx), split=False)):
        return True
    # A borrow of a fresh operand (`items(mkb(40))`) dies with it.
    return any(loan.fresh and not isinstance(loan.key, StorageKey)
               and loan.operand is not expr
               and is_dangling_temporary_arg(ctx, loan.operand)
               for loan in call_loans(expr, MayLend(ctx)))


# Literals whose storage is static: no temporary to outlive.
_STATIC_LITERALS = (TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
                    TpyNoneLiteral, TpyStrLiteral, TpyBytesLiteral)



def keep_head_arguments(ctx: SemanticContext, head: TpyExpr) -> None:
    """Record what a compound statement's head (a `for` iterable, a
    comprehension clause source, a `with` item, a `match` subject) keeps
    until the statement ends, at any depth and under a condition too: an
    argument at a parameter that borrows it (`_parameter_borrows`), and a
    fresh receiver of a non-consuming method or of a kept field read. The lowering stamps the verdict
    on the parameter's slot; the conversion decides what is held. A
    parameter taking ownership, an owning element slot handed over at, an
    `adopts=` result and a static literal keep nothing. A borrow out of
    what the head keeps (`make(2).get()`) lives as long as it does
    (`head_kept_borrows`). A binding that outlives the statement is not
    covered (BUGS.md#record-keeps-fresh-argument-past-statement); the head's
    own object it borrows is (`enclose_head_roots`)."""
    def record(arg: TpyExpr) -> None:
        if isinstance(peel_coerce(arg), _STATIC_LITERALS):
            # Static storage: nothing to keep.
            return
        ctx.head_kept_args.add(arg)
        # The value read under a conversion is the argument as well (a
        # `str` field read handed to a `StrView` parameter).
        ctx.head_kept_args.add(peel_coerce(arg))
        # A tuple literal's elements are parts of the one argument (a lend
        # source names the element it points into).
        if isinstance(peel_coerce(arg), TpyTupleLiteral):
            ctx.head_kept_args.update(peel_coerce(arg).elements)

    def fresh_root(obj: TpyExpr) -> TpyExpr | None:
        # The fresh object `obj` lives in, under any chain of field reads,
        # calls and Deref hops -- the root the lowering seats
        # (`fresh_seat_root`).
        root = fresh_receiver_root(obj, ctx)
        return (root if root is not None and _parameter_borrows(
            ctx.get_expr_type(root), root, ctx, binding=False,
            receiver=True) else None)

    def keep(e: TpyExpr) -> None:
        # A kept part already borrows: the object it is part of holds what
        # it borrows, whatever that object's type (a value-type record
        # owning a buffer too).
        root = (fresh_receiver_root(e, ctx) if e in ctx.head_kept_args
                else None)
        if root is not None and root is not peel_reading_coercions(e):
            # A kept part of a fresh object -- a field, a lent element, a
            # call result pointing into it -- borrows that object: the
            # object is kept, as a method's fresh receiver is, and the part
            # is a borrow of it, no object of its own.
            record(root)
            ctx.head_kept_args.discard(e)
            ctx.head_kept_borrows.add(e)
        ops = call_operands(e)
        if ops is None:
            return
        # A fresh receiver only: a borrow out of a fresh value is no object
        # of its own -- its root is, kept as the receiver it is.
        root = (fresh_root(ops.obj)
                if isinstance(e, TpyMethodCall) and ops.obj is not None
                and not ops.fi.root.is_consuming else None)
        if root is not None:
            record(root)
        # A generator or coroutine frame holds what its parameter does at
        # the instantiated type (`frame_param_lends`: a `str` is copied in).
        frame = frame_factory_callee(ops.fi) or ops.fi.is_async
        for idx, arg in ops.positioned():
            if (0 <= idx < len(ops.fi.params) and not ops.takes_ownership(idx)
                    and idx not in ops.fi.root.adopted_params
                    and not (owning_element_slot(ops.fi.params[idx].type,
                                                 ctx.registry)
                             and owning_arg(ctx, arg) is OwningArg.HANDED_OVER)
                    and _parameter_borrows(
                        ops.fi.params[idx].type, arg, ctx, frame=frame,
                        binding=protocol_binding(ops.fi))):
                record(arg)

    def visit(e: TpyExpr) -> None:
        if e is not head and isinstance(e, OWN_SCOPES):
            return
        keep(e)
        for child in e.children():
            visit(child)

    def borrows(e: TpyExpr) -> None:
        if e is not head and isinstance(e, OWN_SCOPES):
            return
        for child in e.children():
            borrows(child)
        if _borrows_kept_roots(ctx, e):
            ctx.head_kept_borrows.add(e)

    visit(head)
    borrows(head)


def enclose_head_roots(ctx: SemanticContext, value: TpyExpr,
                       target_t: TpyType | None) -> None:
    """Record the fresh values `value` -- what a name the statement binds
    and reads after it holds, at the name's type `target_t` as substituted
    for this statement -- borrows from (`borrow_roots`) as storage the
    enclosing scope holds. A value that cannot carry a borrow (a copy of a
    `str`, a number) keeps nothing; a reference type aliases."""
    # A `str` / `bytes` value handed back, its form open, binds as the
    # owned value, as its concrete twin does.
    bare = held_type(target_t) if target_t is not None else None
    if bare is not None and bare.is_value_type() and not may_hold_pointer(bare):
        return
    # An enclosed root keeps what it borrows itself (`Mgr(Src(6).box)`
    # holding a pointer into `Src(6)`): enclosed as well.
    todo = list(borrow_roots(ctx, value) or ())
    while todo:
        root = todo.pop()
        if root in ctx.head_enclosed_roots:
            continue
        if is_dangling_temporary_arg(ctx, root):
            ctx.head_enclosed_roots.add(root)
            todo.extend(borrow_roots(ctx, root) or ())
    _refuse_unseen_stored_address(ctx, value)


def _refuse_unseen_stored_address(ctx: SemanticContext,
                                  value: TpyExpr) -> None:
    """Refuse a constructor under `value` -- what a name the statement
    binds and reads after it holds -- that keeps the address of a
    temporary of the statement (`addr_escapes_params`) no enclosed root
    covers: the borrow facts (`call_loans`) do not record such a store
    (BUGS.md#ctor-ptr-store-not-a-loan), so nothing keeps the temporary
    for the name, which would read it after it dies."""
    ctors: list[TpyCall] = []

    def visit(e: TpyExpr) -> bool:
        fi = getattr(e, "resolved_function_info", None)
        if isinstance(e, TpyCall) and fi is not None and fi.initializes_type:
            ctors.append(e)
        return True

    walk_expr_tree(value, visit)
    for e in ctors:
        fi = e.resolved_function_info
        for idx in sorted(fi.root.addr_escapes_params):
            if not 0 <= idx < len(e.args):
                continue
            root = _field_read_root(ctx, e.args[idx])
            if (is_dangling_temporary_arg(ctx, root)
                    and root not in ctx.head_enclosed_roots):
                raise ctx.error(
                    f"'{fi.name}' keeps the address of a temporary this "
                    f"statement destroys, and the name the `with` binds is "
                    f"read after the statement. Bind the temporary to a "
                    f"local first", e.args[idx])


def borrow_roots(ctx: SemanticContext,
                 e: TpyExpr) -> 'tuple[TpyExpr, ...] | None':
    """The values `e`'s value borrows from (`call_loans`' fresh loans),
    through a borrow of a borrow (`make(2).get()`, at any depth of the
    chain), down to an operand its head keeps or one that borrows nothing
    fresh itself. None when `e` borrows nothing fresh."""
    loans = [loan for loan in call_loans(e, MayLend(ctx))
             if loan.fresh and not isinstance(loan.key, StorageKey)
             and loan.operand is not e]
    if not loans:
        return None
    roots: list[TpyExpr] = []
    for loan in loans:
        op = _field_chain_root(ctx, loan.operand)
        deeper = (None if head_kept_argument(ctx, op)
                  else borrow_roots(ctx, op))
        roots.extend(deeper if deeper is not None else (op,))
    return tuple(roots)


def _field_chain_root(ctx: SemanticContext, e: TpyExpr) -> TpyExpr:
    """The object a part of a fresh value -- a field, a lent element, a
    call result pointing into it (`mkh().b.c`, `mk()[0].cm`,
    `mk().get()`) -- is part of, through a chain of any depth and its
    conversions (`fresh_receiver_root`): the part is a borrow of
    that object, no object of its own -- the root `keep_head_arguments`
    records. Any other value is its own root."""
    root = fresh_receiver_root(e, ctx)
    return (root if root is not None
            and root is not peel_reading_coercions(e) else e)


def _field_read_root(ctx: SemanticContext, e: TpyExpr) -> TpyExpr:
    """The object a field read of a fresh value (`mkh().b.c`) is part of,
    through field reads only: the reach of the stored-address refusal
    (`_refuse_unseen_stored_address`), which an element read does not
    widen. Any other value is its own root."""
    root = e
    while True:
        bare = peel_coerce(root)
        if not (isinstance(bare, TpyFieldAccess)
                and is_rvalue_source(ctx, bare.obj)):
            return root
        if pointee_step(ctx, bare):
            # The field names the pointee's storage, not part of the
            # dying pointer value.
            return root
        root = bare.obj


OWN_SCOPES = (TpyLambda, TpyListComprehension, TpySetComprehension,
               TpyDictComprehension, TpyGeneratorExpression)


def _parameter_borrows(ptype: TpyType | None, arg: TpyExpr,
                       ctx: SemanticContext, *, frame: bool = False,
                       binding: bool, receiver: bool = False) -> bool:
    """Whether a parameter of type `ptype` borrows argument `arg` rather
    than taking a value of its own, at the type the call instantiates it:
    a structural protocol at its concrete twin (`sum(xs)` over `int32`
    takes values), an open `T` at the argument's type -- then the one
    predicate of what a callee's result can borrow (`param_type_can_lend`),
    or at a generator or coroutine (`frame`) of what its frame holds by
    reference (`frame_param_lends`: a `str` is copied in). A `receiver`
    binds `self` by reference whatever its type, so a value holding a
    pointer can be lent as well."""
    t = instantiated_slot(ptype, arg, ctx, frame=frame, binding=binding)
    if t is None:
        return False
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if isinstance(bare, TypeParamRef):
        return False
    if frame:
        return frame_param_lends(bare)
    return param_type_can_lend(bare, callables=False, pointers=receiver)


def _leaf_is_durable(leaf: Leaf) -> bool:
    """A LIFETIME leaf PROVEN to outlive the statement: a name, static
    storage, a module or class read, or nothing at all."""
    return leaf.static_read or leaf.kind in (
        LeafKind.PLACE, LeafKind.STATIC, LeafKind.NULL, LeafKind.CONSTANT,
        LeafKind.GLOBAL)


def _leaf_in_value_element(leaf: Leaf, ctx: SemanticContext) -> bool:
    """The climb reached the leaf through an element read whose value is a
    value of its own (a `str` element of a list, a tuple's value element):
    the keep plan takes such a read as a copy, so it seats nothing of the
    container for it. A reference element names its object, a slice and a
    view element view storage, and are no copy."""
    for step in leaf.path:
        if not (step.kind is StepKind.INDEX
                and isinstance(step.node, TpySubscript)
                and step.node.slice_function_info is None):
            continue
        t = ctx.get_expr_type(step.node)
        bare = unwrap_readonly(t) if t is not None else None
        if (bare is not None and bare.is_value_type()
                and not is_borrowing_view_type(bare)):
            return True
    return False


def _storage_proven(expr: TpyExpr, ctx: SemanticContext,
                    seated: Callable[[Leaf], bool]) -> bool:
    """Whether the storage `expr`'s value views is PROVEN to outlive the
    statement (the temporary-argument warning's question): no coercion on
    the way builds a value of its own, and every LIFETIME leaf is durable
    (`_leaf_is_durable`), a temporary `seated` says the statement holds --
    not the object a value element is read from, nor a fresh result that
    may hold a pointer to what no policy names -- or a call result no
    operand names whose operands that can lend are each durable."""
    policy = TempLend(ctx)
    found = leaves(expr, policy, split=False)
    if not found:
        return False
    for leaf in found:
        built = next((step.node for step in leaf.path
                      if step.kind is StepKind.COERCE
                      and not coercion_reads_operand(step.node)), None)
        if built is not None:
            if built.coercion.operand_storage is OperandStorage.STATIC:
                # A view of static storage (a `char`'s string).
                continue
            # The climb went through a coercion that builds a value of its
            # own (a view copied into an owned `String`): that value is the
            # storage, a temporary no seat names.
            return False
        if _leaf_is_durable(leaf):
            continue
        if leaf.kind is LeafKind.UNNAMED:
            ops = call_operands(leaf.node)
            if ops is None or not all(
                    _storage_proven(op, ctx, lambda _leaf: False)
                    for i, op in ops.indexed()
                    if not 0 <= i < len(ops.fi.params)
                    or slot_can_lend(ops.fi.params[i].type)):
                return False
            continue
        t = ctx.get_expr_type(leaf.node)
        if not (leaf_is_temporary(leaf)
                and not _leaf_in_value_element(leaf, ctx)
                and not (leaf.at_call and t is not None
                         and may_hold_pointer(t))
                and seated(leaf)):
            return False
    return True


def temp_arg_kept_alive(fi: FunctionInfo, idx: int, arg: TpyExpr,
                        slot: TpyType | None, ctx: SemanticContext) -> bool:
    """Whether a temporary argument outlives the statement although the
    callee's result borrows it, so the dangle warnings below must stay
    silent: the compiler hoists a frame factory's argument (and a
    generator method's constructor receiver) into a named local, a
    container handed over at an owning element slot moves into the
    callee's frame, and a body-less lazy combinator (`zip`,
    `enumerate`, ...) OWNS a temporary -- its rvalue flavor moves the
    argument in.

    The hoist asks the lowering row's own shape predicate rather than a
    second copy of it: a warning that disagreed with the hoist would either
    fire on code the compiler already made safe, or go quiet on a shape it
    never hoisted.

    A compound statement's head keeps its fresh arguments until the
    statement ends (`keep_head_arguments`)."""
    if head_kept_argument(ctx, arg, borrows=True):
        return True
    if idx == -1:
        # A generator method's constructor receiver is seated on a named
        # local the loop outlives.
        return fi.is_generator and frame_receiver_temp(arg, ctx)
    if idx < 0 or idx >= len(fi.params):
        return False
    if not frame_factory_callee(fi):
        return iterator_source_callee(fi)
    # A frame owns what its parameter takes by ownership (`Own[T]`).
    root_params = fi.root.params
    if (idx < len(root_params) and root_params[idx].type is not None
            and param_takes_ownership(root_params[idx].type)):
        return True
    # A container handed over at an owning element slot moves into the
    # frame, which then owns it by value, whatever spells the argument.
    if (owning_element_slot(fi.params[idx].type, ctx.registry)
            and owning_arg(ctx, arg) is OwningArg.HANDED_OVER):
        return True
    if frame_temp_arg_source(arg, slot, ctx) is not None:
        return True
    # A part of what the argument lends lives as that storage does
    # (`_storage_proven`), each temporary of it one the hoist seats as it
    # would the argument itself.
    # The fresh object each operand the argument may be is part of: a
    # select's arm is seated in its arm.
    roots = [fresh_receiver_root(operand, ctx)
             for operand in receiver_leaves(arg)]

    def seated(leaf: Leaf) -> bool:
        # What the lowering seats of it: a temporary the frame hoist takes
        # as a call's operand, or the fresh object the argument is part of.
        node = peel_coerce(leaf.node)
        return (frame_temp_arg_source(node, slot, ctx) is not None
                and (bool(leaf.calls) or any(node is r for r in roots)))

    return _storage_proven(arg, ctx, seated)


def _borrows_kept_roots(ctx: SemanticContext, arg: TpyExpr) -> bool:
    """Whether `arg` is a borrow out of fresh values a compound head keeps
    (`make(2).get()` with `make(2)` kept as the receiver it is): every root
    it borrows from (`borrow_roots`) is kept, so it lives as long as they
    do."""
    roots = borrow_roots(ctx, arg)
    return roots is not None and all(head_kept_argument(ctx, r)
                                     for r in roots)


def temp_arg_spelling(fi: FunctionInfo, idx: int) -> str:
    """How a diagnostic names argument `idx` of a call of `fi`: by its
    parameter's name, or by position for a callable value, whose
    parameters have no source names."""
    if fi.root.is_callable_value:
        return f"argument {idx + 1}"
    return f"argument '{fi.params[idx].name}'"


def hold_whole(bt: 'BorrowTracker', borrower: Holder,
               roots: Iterable[StorageKey]) -> None:
    """File the loan of a result that keeps these roots only as whole
    objects: growing them leaves it valid, moving them away does not. It
    merges, so a capture that is also the source stays iterated."""
    for root in roots:
        bt.add_borrow(root, borrower, BorrowKind.ALIAS, merge=True)


class IterationLoan(NamedTuple):
    """What `register_iteration_loans` found out about one iteration.

    `sources` (the keys of `loans`) is the storage a loop variable's element
    comes out of (what a write through the variable climbs to);
    `elem_sources`, when the iterator's
    yield names it, the same per tuple element. `unplaceable` marks a rooted
    lvalue chain too deep for a loan key: the iteration hands out references
    into storage nothing guards.
    """

    elem_sources: list[list[StorageKey]] | None = None
    unplaceable: bool = False
    # The ITER loans filed, by storage key.
    loans: list[tuple[StorageKey, LoanInfo]] = []

    @property
    def sources(self) -> list[StorageKey]:
        return [key for key, _ in self.loans]


class _BorrowedOperand(NamedTuple):
    """One source (`call_lend_sources`) a call iterable's result points
    into: its parameter index (-1 = the receiver), the expression, the
    storage keys it lends (empty when it has none -- a temporary) and the
    slot it fills."""
    idx: int
    arg: TpyExpr
    sources: list[StorageKey]
    slot: TpyType | None = None


def _sources_by_idx(operands: 'list[_BorrowedOperand]'
                    ) -> dict[int, _BorrowedOperand]:
    """The operands per parameter index, the lending elements of one
    tuple-literal argument merged into one entry."""
    out: dict[int, _BorrowedOperand] = {}
    for op in operands:
        prev = out.get(op.idx)
        out[op.idx] = (op if prev is None else
                       prev._replace(sources=prev.sources + op.sources))
    return out


class IteratedStorage(NamedTuple):
    """The storage iterating an expression borrows, decided without filing
    anything: the ITER loans (key and place), the roots it holds only
    whole, and -- for a call iterable -- the callee and the operands the
    loans came from. `unplaceable` is the too-deep lvalue chain of
    `register_iteration_loans`."""
    loans: list[tuple[StorageKey, LoanInfo]]
    held_whole: list[StorageKey]
    callee: FunctionInfo | None = None
    operands: list[_BorrowedOperand] = []
    unplaceable: bool = False


def iteration_yields_copies(ctx: SemanticContext, iterable_type: TpyType,
                            depth: int = 0) -> bool:
    """Whether iterating this source hands the element out by value, into
    the per-step result the loop variable then reads, rather than lending
    an element the source holds: the iteration loan names what the
    iterator WALKS, not what the loop variable views. A generator /
    genexpr, a user type's `__iter__` returning one, and a user
    iterator's `__next__` answer by their element; a user type this cannot
    resolve counts as copying."""
    inner = unwrap_readonly(unwrap_own(unwrap_ref_type(iterable_type)))
    if isinstance(inner, GenExprType):
        return not yield_uses_borrow_slot(inner.element_type)
    if (is_protocol_type(inner) and isinstance(inner, NominalType)
            and inner.qualified_name() == "typing.Iterator" and inner.type_args
            and isinstance(inner.type_args[0], TpyType)):
        return not yield_uses_borrow_slot(inner.type_args[0])
    if not (isinstance(inner, NominalType) and inner.is_user_record):
        return False
    record = ctx.registry.get_record_for_type(inner)
    if record is None or depth > 4:
        return True
    iters = record.get_method_overloads("__iter__")
    if iters and unwrap_readonly(iters[0].return_type) != inner:
        return iteration_yields_copies(ctx, iters[0].return_type, depth + 1)
    nexts = record.get_method_overloads("__next__")
    return not (nexts and yield_uses_borrow_slot(nexts[0].return_type))


def iterated_storage(ctx: SemanticContext, iterable: TpyExpr) -> IteratedStorage:
    """Which named storage iterating `iterable` borrows -- the one answer
    behind every iteration loan. `register_iteration_loans` files it for a
    loop or a comprehension; a generator expression's frame files the part
    of it that a name free in its body spells -- a capture, or a module
    global the body reads directly -- since inside the frame the source
    param and that name are two names for one container.

    An iteration borrows the storage it iterates: the container itself
    when the iterable names one, and the container an ELEMENT came out
    of when it is a subscript -- `LoanInfo.on_element` plus the
    element's `elem_index`, so a mutation of a sibling element is told
    apart from a mutation of the borrowed one.

    A loan is keyed only where `loan_key` spells a key: a NAME,
    a one-hop element (subscript), a one-hop FIELD. A deeper chain has no
    loan and answers `unplaceable`, so the lowering refuses the loop
    rather than iterate storage nothing guards. The flag is the key
    question itself, so it is decided once, here, where the key is computed.

    The flag is asked of the @property read too: a getter is keyed at one
    hop like the stored field it reads through, and unkeyable deeper, and
    the resumable route holds its iterator across suspensions, where a
    caller's mutation of the returned container can reach it. What the
    one-hop answer does NOT mean is that the loan sits on the iterated
    container -- the provenance arm keys it on the receiver ROOT (see
    BUGS.md#property-iter-loan-misses-getter-storage).
    """
    is_getter = is_property_getter_read(iterable)
    unplaceable = False
    if is_getter or isinstance(iterable, (TpyName, TpySubscript, TpyFieldAccess)):
        key = loan_key(iterable)
        unplaceable = not isinstance(key, LoanKey)
        if not is_getter:
            if not isinstance(key, LoanKey):
                return IteratedStorage([], [], unplaceable=True)
            # A subscript iterates an ELEMENT of the storage its key names,
            # whatever the container -- every subscript names its element
            # here; every other lvalue spelling iterates the storage itself.
            loan = LoanInfo(BorrowKind.ITER, key.index is not None,
                            element_index_key(key.index.index)
                            if key.index is not None else None)
            return IteratedStorage([(key.key, loan)], [])
    return _provenance_storage(ctx, iterable)._replace(unplaceable=unplaceable)


def _provenance_storage(ctx: SemanticContext,
                        iterable: TpyExpr) -> IteratedStorage:
    """`iterated_storage` when the iterable is a CALL.

    A call result borrows whatever the callee's `return_borrows_from`
    names, so the loan goes on those source containers (`call_loans` under
    MAY, through a nested lending call or a select argument too): the call
    expression itself has no storage key a mutating receiver could ever be
    resolved to. A @property read IS such a call, which is why
    `iterated_storage` hands it here rather than keying a field path.

    The sync for-each reaches it with a borrowing call iterable
    (`for b in pick(rows):` warns on `rows.append`); the async route
    reaches it only for a call whose callee carries no borrow provenance
    (`async for v in Countdown(3)`), because a BORROW-returning call or
    property iterable is a located reject at lowering there
    (`call.ret_type.record_borrow` for a function call, `method.ret_type`
    for a method or a property getter). Sharing the arm is what keeps the
    row lifting those rejects from leaving the async route with no loan.
    """
    if not isinstance(iterable, (TpyCall, TpyMethodCall,
                                 TpyGeneratorExpression)):
        return IteratedStorage([], [])
    fi_iter = call_callee(iterable)
    if fi_iter is None:
        return IteratedStorage([], [])
    loans: list[tuple[StorageKey, LoanInfo]] = []
    held_whole: list[StorageKey] = []
    borrowed: list[_BorrowedOperand] = []
    # Only a PROVEN root: an assumed one (a callee whose facts are pending)
    # would file a hard ITER loan -- and its invalidation warning -- on a
    # name the callee may never lend, by declaration order.
    found = [loan for loan in call_loans(iterable, MayLend(ctx))
             if not (loan.assumed or loan.temp_backed)]
    if not found:
        return IteratedStorage([], [])
    for loan in found:
        src = loan.source
        keys = [loan.key] if isinstance(loan.key, StorageKey) else []
        if loan.held_whole and src.idx >= 0:
            held_whole.extend(keys)
            continue
        # A receiver lent only by declaration is a FIELD loan, as a bound
        # result's is: the loop variable's writes climb it, and the storage
        # it names is not known to be the receiver's -- with no key it is no
        # evidence the result lives in it, temporary or not (the body
        # reached the result through a `Ptr` or a global).
        receiver_declared = loan.declared_only and src.idx == -1
        if receiver_declared and not keys:
            continue
        borrowed.append(_BorrowedOperand(src.idx, src.expr, keys, src.slot))
        kind = BorrowKind.FIELD if receiver_declared else BorrowKind.ITER
        loans.extend((key, LoanInfo(kind, loan.on_element, loan.elem_index))
                     for key in keys)
    loans.extend(frame_capture_loans(iterable))
    return IteratedStorage(loans, held_whole, fi_iter, borrowed)


def frame_capture_loans(gx: TpyExpr) -> list[tuple[StorageKey, LoanInfo]]:
    """The places a generator expression's inner `for` clauses iterate inside
    its captures, held across pulls; an element index naming an outer
    clause's target names nothing at the creation, so it becomes unknown."""
    if (not isinstance(gx, TpyGeneratorExpression) or gx.frame_func is None
            or gx.frame_creation is None):
        return []
    func = gx.frame_func
    out: list[tuple[StorageKey, LoanInfo]] = []
    for key, info in func.genexpr_inner_loans:
        ei = info.elem_index
        if ei is not None and ei[0] == "name" and ei[1] not in func.capture_params:
            info = replace(info, elem_index=None)
        out.append((key, info))
    return out


def genexpr_iterated_roots(func: TpyFunction) -> set[str]:
    """The capture roots a generator expression's inner clauses iterate."""
    return {key.root for key, _ in func.genexpr_inner_loans}


def iter_receiver_callee(ctx: 'SemanticContext', iterable_type: 'TpyType',
                         method: str = "__iter__", *,
                         readonly: bool = False) -> FunctionInfo | None:
    """The user `__iter__` (or `method`: a self-iterator's `__next__`) a
    `for` over `iterable_type` calls (MRO walk: an inherited one mutates
    the receiver too) -- of a `@dispatch` pair the one a `readonly`
    receiver selects (`receiver_dunder`) -- or None."""
    record_info = ctx.registry.get_record_for_type(iterable_type)
    if record_info is None:
        return None
    variants = [fi for fi in ctx.registry.get_method_overloads_with_parents(
                    record_info, method) if not fi.is_consuming]
    if len(variants) > 1 and ctx.protocols is not None:
        try:
            picked = ctx.protocols.type_ops.receiver_dunder(
                iterable_type, method, readonly, is_consuming=False)
        except OverloadAmbiguityError:
            # Only variants taking arguments tie on `__iter__()`, and a loop
            # over such a set is refused ("Cannot iterate over type").
            picked = None
        if picked is not None:
            return picked
    return variants[0] if variants else None


def loop_steps(ctx: 'SemanticContext', source: 'TpyType', readonly: bool, *,
               is_async: bool = False,
               consuming: FunctionInfo | None = None) -> LoopSteps | None:
    """Which functions a loop over a value of type `source` runs, a
    function of the type alone; `consuming` is the `__iter__` the source is
    given up to. None for a type no loop iterates."""
    t = peel_slot(source)
    iter_name, next_name = (("__aiter__", "__anext__") if is_async
                            else ("__iter__", "__next__"))
    if (isinstance(t, (GenExprType, ConcreteGenType, ListRepeatType))
            or is_enum_type(t) or is_range(t) or is_iterator_adapter(t)):
        return LoopSteps(LoopHow.INTRINSIC)
    if isinstance(t, TypeParamRef) or is_protocol_type(t):
        return LoopSteps(LoopHow.BY_VALUE)
    it = consuming
    if it is None and (is_async or builtin_modules.get_iter_element_type(
            t, registry=ctx.registry) is not None):
        it = iter_receiver_callee(ctx, t, iter_name, readonly=readonly)
    if it is None:
        nx = iter_receiver_callee(ctx, t, next_name, readonly=readonly)
        return (LoopSteps(LoopHow.STEP_SOURCE, next_fi=nx)
                if nx is not None else None)
    ret = it.return_type
    if isinstance(t, NominalType):
        # An `__iter__(self) -> T` steps what `T` is here.
        ret = ctx.protocols.type_ops.bind_inherited_method(it, t)[1].return_type
    ret = unwrap_ref_type(ret)
    # `-> Own[C]` in class `C` is a fresh object of its own class.
    hands_back = (not isinstance(ret, OwnType)
                  and ctx.protocols.returns_self(t, ret))
    stepped = t if hands_back else peel_slot(ret)
    return LoopSteps(
        LoopHow.STEP_SOURCE if hands_back else LoopHow.CALL_ITER, it,
        None if is_protocol_type(stepped) else iter_receiver_callee(
            ctx, stepped, next_name,
            readonly=readonly if hands_back
            else isinstance(unwrap_own(ret), ReadonlyType)),
        consumes=consuming is not None)


def _loop_var_climbs(ctx: 'SemanticContext', iterable_expr: TpyExpr,
                     loop_var: bool) -> bool:
    """Whether the handle an `__iter__` lends is reached only through a loop
    variable whose writes climb to the iterable: the loop variable's
    `loop_var_iterable` sources, the iteration's loans
    (`register_iteration_loans`), which a write through it -- direct, by a
    callee it is passed to, or inside a nested def -- climbs. Only a `for`
    statement takes the exemption; a comprehension does not."""
    return loop_var and bool(iterated_storage(ctx, iterable_expr).loans)


def check_iter_receiver_loans(ctx: 'SemanticContext', iterable_expr: TpyExpr,
                              iterable_type: 'TpyType', *,
                              loop_var: bool = False) -> None:
    """The loan half of `_record_iter_receiver_mutation`, for a caller that
    files the iteration's own loan in between: a mutating `__iter__` runs
    before that loan exists, so it must not be reported as a mutation of the
    storage being iterated."""
    iter_fi = iter_receiver_callee(
        ctx, iterable_type, readonly=receiver_is_readonly(ctx, iterable_expr))
    if iter_fi is not None and implicit_call_mutates_receiver(
            ctx, iterable_expr, iter_fi,
            handle_climbs=_loop_var_climbs(ctx, iterable_expr, loop_var)):
        check_receiver_call_loans(ctx, iterable_expr, iterable_type,
                                  "__iter__", iterable_expr, callee=iter_fi)


def _record_iter_receiver_mutation(
    ctx: 'SemanticContext', iterable_expr: TpyExpr, iterable_type: 'TpyType',
    *, check_loans: bool = True, loop_var: bool = False,
) -> None:
    """Record that iterating `iterable_expr` calls its `__iter__`.

    `for v in obj:` is an implicit `obj.__iter__()` call: a mutating one
    needs a non-const receiver and may invalidate loans into it.
    `check_loans=False` when the caller asked the loan question before
    filing the iteration's own loan. `loop_var` when a `for` statement's
    loop variable takes the elements (`_loop_var_climbs`).
    """
    iter_fi = iter_receiver_callee(
        ctx, iterable_type, readonly=receiver_is_readonly(ctx, iterable_expr))
    if iter_fi is None:
        return
    # An rvalue iterable (a call result) has no durable root to credit, but
    # a readonly one still rejects a mutating `__iter__`. A loop variable's
    # climb cannot change that verdict: only an @auto_readonly pair lends a
    # handle, and a readonly receiver runs its const clone.
    if not origin_shared(ctx, iterable_expr):
        check_implicit_readonly_receiver(ctx, iterable_expr, iter_fi,
                                         "__iter__", iterable_expr)
        return
    credit_implicit_receiver_call(
        ctx, iterable_expr, iterable_type, iter_fi, "__iter__", iterable_expr,
        check_loans=check_loans,
        handle_climbs=_loop_var_climbs(ctx, iterable_expr, loop_var))


def register_iteration_loans(
        ctx: SemanticContext, holder: IterHolder, iterable: TpyExpr,
        iterable_type: TpyType,
        extra_loans: Iterable[tuple[StorageKey, LoanInfo]] = (),
        excluded_roots: Iterable[str] = ()) -> IterationLoan:
    """File the iteration's borrow of the storage it iterates
    (`iterated_storage`), plus `extra_loans` the caller knows the same
    iteration holds, under `holder`: the running iterator of this one loop
    or comprehension clause.

    One registration serves every iterating construct. `async for` borrows
    the same storage the sync loop does: `__aiter__` is user code and
    may hand back an iterator holding a pointer into the iterable, which
    the frame then keeps across every suspension. A comprehension walks a
    begin/end pair its own condition or element may reallocate under. So
    none of them may answer the invalidation question differently.

    Every loan MERGES with what the holder already has on the key: the
    iterated storage and an extra loan may name the same key, and the
    coarser loan must not replace the finer one.

    `excluded_roots` names storage the iterating code cannot reach by
    name: a comprehension whose target shadows its source's root.
    """
    keep_head_arguments(ctx, iterable)
    bt = ctx.func.borrow_tracker
    storage = iterated_storage(ctx, iterable)
    excluded = set(excluded_roots)
    hold_whole(bt, holder,
               [r for r in storage.held_whole if r.as_name() not in excluded])
    for key, loan in [*storage.loans, *extra_loans]:
        if key.root in excluded:
            continue
        bt.add_borrow(key, holder, loan.kind, on_element=loan.on_element,
                      elem_index=loan.elem_index, merge=True)
    for key in frame_operand_keys(iterable, ctx,
                                  ctx.declared_type):
        # A frame keeps what it holds until it is destroyed, its receiver
        # included, which MAY does not name
        # (BUGS.md#generator-method-receiver-borrow-unrepresented): no move
        # out of it while the loop runs.
        if key.root not in excluded:
            bt.add_borrow(key, holder, BorrowKind.OPAQUE, merge=True)
    if storage.callee is None:
        if isinstance(iterable, TpyName) and not storage.unplaceable:
            # A protocol- or TypeParamRef-typed iterable is advanced
            # through a method that mutates iterator state, so the
            # generated param must be `T&`, not `const T&` -- unless the
            # protocol's methods all promise not to write it. A concrete
            # type gets the same verdict from the call itself. A protocol's
            # write is one only where the argument's own members write
            # (`CallArgWrites.twin_members`).
            inner = unwrap_ref_type(unwrap_readonly(iterable_type))
            if isinstance(inner, TypeParamRef):
                mark_roots(ctx, [StorageKey.of_name(iterable.name)], MarkRequest())
            elif (is_protocol_type(inner)
                    and not protocol_is_const(protocol_info_of(inner))):
                mark_roots(ctx, [StorageKey.of_name(iterable.name)],
                           MarkRequest(protocol_only=not is_dyn_protocol(inner)))
        return IterationLoan(unplaceable=storage.unplaceable,
                             loans=storage.loans)
    # An iterable's temporary operand needs no warning: the loop's head
    # keeps it until the loop ends (`keep_head_arguments`), a borrow out of
    # one with it (`temp_arg_kept_alive`).
    fi_iter = storage.callee
    if not storage.loans:
        return IterationLoan(unplaceable=storage.unplaceable)
    srcs_by_idx = {idx: op.sources
                   for idx, op in _sources_by_idx(storage.operands).items()}
    return IterationLoan(_yield_elem_sources(fi_iter, srcs_by_idx),
                         unplaceable=storage.unplaceable,
                         loans=storage.loans)


def _declared_readonly_param(fi: FunctionInfo, idx: int) -> bool:
    """Whether parameter `idx` of the stub is declared `readonly[...]`, the
    one fact that says a bodyless callee leaves that argument alone."""
    params = fi.root.params
    return (0 <= idx < len(params)
            and isinstance(params[idx].type, ReadonlyType))

def iterator_advanced_twice(ctx: 'SemanticContext', exprs: 'list[TpyExpr]'
                            ) -> 'tuple[TpyCallLike, str] | None':
    """The second borrow-declared call in one statement's expressions that
    hands back a reference to a STEP of an iterator an earlier one in the
    same statement also advances (`t = (next(g, d).v, next(g, d).v)`), with
    the iterator's name; or None. A step reference is valid only until the
    next advance, so the first reference would read the second step.

    A STOPGAP for BUGS.md#next-step-reference-outlived-by-advance, which
    MIR's step-loan model replaces: it sees only advances spelled in the
    statement, not a consumer advancing the iterator through a capture or a
    global. A COPY result holds no reference, a BORROW is a container's
    element, and a value-type element (`next(it, 0)`) is not
    borrow-declared, so none of them counts. Neither does a `result=`
    "element" operand that is a CONTAINER the callee leaves alone -- a `@readonly`
    stub's receiver, a `readonly[...]` parameter (`d.get(k, P(0))`): its element is not a step, and a second call leaves it in
    place. A callee that mutates the container (`b.grow_or(P(0))`) may move
    the first call's element, so it counts like an advance."""
    seen: set[str] = set()
    found: list[tuple[TpyCallLike, str]] = []

    def visit(node: TpyExpr) -> bool:
        if found or isinstance(node, TpyLambda):
            return False
        # Only a REFERENCE_VALUE result points at a step: a BORROW is a
        # container's element, which a second walk leaves in place.
        if (isinstance(node, TpyCallLike)
                and node.result_form is ResultForm.REFERENCE_VALUE):
            ops = call_operands(node)
            lent = (call_lend_sources(
                        ops, ops.fi.root.element_borrows_from,
                        analyzer=ctx,
                        declared_of=ctx.declared_type)
                    if ops is not None else [])
            for src in lent:
                # The fact that the callee leaves the container alone is
                # per operand: `@readonly` speaks for the receiver only, a
                # parameter is left alone when it is declared readonly.
                untouched = (ops.fi.root.declared_readonly if src.idx == -1
                             else _declared_readonly_param(ops.fi, src.idx))
                if (untouched
                        and iter_element_source(ctx.get_expr_type(src.expr),
                                                ctx.registry)
                        is IterElementSource.CONTAINER):
                    continue
                root = src.expr
                while isinstance(root, (TpyCoerce, TpyFieldAccess,
                                        TpySubscript)):
                    root = root.expr if isinstance(root, TpyCoerce) else root.obj
                if not isinstance(root, TpyName):
                    continue
                if root.name in seen:
                    found.append((node, root.name))
                    return False
                seen.add(root.name)
        return True

    for expr in exprs:
        walk_expr_tree(expr, visit)
    return found[0] if found else None
