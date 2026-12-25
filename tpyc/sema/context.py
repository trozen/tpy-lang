"""
TurboPython Semantic Analysis Context

Contains the shared state that is passed to all semantic analysis components.
"""

from __future__ import annotations
import os
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import (Any, Callable, Iterable, Iterator, NamedTuple, NoReturn,
                    Sequence, TYPE_CHECKING)

from ..holders import Holder, IterHolder
from ..identity_map import SHARE, SKIP, IdentityMap, IdentitySet, seed_identity
from ..macro_loader import MacroRegistry
from .call_sites import ResolverSite
from ..parse.nodes import (DefaultReferent, SourceLocation, TpyIfExpr, TryTier,
                          binds_before, bound_callee, is_bound_callee,
                          name_path, visible_type_params, walk_expr_tree)
from ..parse.imports import EvalKind
from .. import qnames
from . import own_copy
from .value_range import ValueRange
from .elem_paths import ElemPath
from .landings import (PublishedLandings, forget_holder,
                       publish as publish_landings)
from .pending_num import at_path
from .takings import copies_at, kept_by_several, merge as merge_takings
from .settled import merge_settled
from .def_reach import Reach, def_reach, reach_at
from .call_writes import structural_protocol_slot
from ..facts import (FACT_CHECKS, Fact, Seal, check_trait_query, close_trait_window,
                     is_published, open_trait_window)

if TYPE_CHECKING:
    from .registration import LateGroup
    from ..parse import (TpyBinOp, TpyComprehensionGenerator, TpyForEach,
                         TpyGeneratorExpression)
    from .flow_facts import FlowFacts
    from .pending_num import DeferredIntOp, PendingNumCell
    from ..parse.type_resolver import TypeResolver
    from ..import_order import ReaderView
    from .loop_frames import (PendingLoopFrameCall, PendingSourceWrite,
                              WithExitCheck)
    from .scope_tracker import DeferredEscape
    from .slot_hint import ClassMember, SlotHint
    from .statements import StatementAnalyzer
    from .expressions import ExpressionAnalyzer
    from .protocols import ProtocolChecker

from ..typesys import (
    admits_generator_return, DefaultLandings,
    FieldInfo, ModuleVarInfo,
    unwrap_send_sync, FinalType, TypeAliasInfo, cell_alias_decl,
    CallArgWrites, body_open_type_params, is_value_type_bound, LiteralValue, contains_type_kind_param,
    nests_pending_view, generic_opt_trait_type, open_type_param, NoneType, CallableType,
    global_tuple_binding_type, disambiguated_pair,
    contains_hole, replace_holes, undeduced_hole_message,
    TpyType, TypeRegistry, ContainerLiteralInfo, ListLiteralInfo, ViewTypeFamily, ViewVarInfo, TypeParamKind, IntLiteralType,
    INT32, BIGINT, NominalType, ReadonlyType, OwnType, OptionalType, TupleType,
    PtrType, Comparison, LoopSteps,
    RecursiveAliasInstanceType, recursive_union_alternatives, ConcreteFrameType,
    ConcreteGenType,
    PendingContainerType, PendingListType, PendingDictType, PendingSetType,
    UnknownElementType,
    PendingGenericInstanceType, PendingGenericInstanceInfo,
    PendingViewType, PendingStrType, VIEW_TYPE_FAMILIES,
    unwrap_own, unwrap_readonly, unwrap_ref_type, unwrap_qualifiers,
    resolve_int_literals,
    FunctionInfo, MutationCallEdge, ParamInfo, RecordInfo,
    is_dyn_protocol, contains_pending_leaf, TypeParamRef,
    is_indirection_type, record_owner, is_protocol_type, contains_type_param,
    inner_type_param_names, opt_payload_collapses, slot_optional,
    copied_value_type,
)
from .literal_utils import NO_VALUE
from ..modules.type_resolution import traversed_once
from ..compilation_context import get_current_compiler
from ..namespace import (BindingKind, Blocked, BodyBinding, ConstantDecl,
                         ConstantKind, NameBinding, Namespace,
                         body_binding_note)
from ..symbol_binding import (SymbolBinding, SymbolKind, lookup_imported,
                              install_binding, resolve_definer,
                              resolve_type_path, walk_attribute_chain)
from ..placement import PlacementTable
from ..run_bindings import ModuleBindings, RunBinding, RunBindingKind
from ..type_def_registry import (TypeDef, enum_info_of, get_type_def,
                                 int_traits_of, is_borrowing_view_type)
from ..parse import (
    TpyExpr, TpyStmt, TpyRecord, TpyFunction, TpyVarDecl, TpyMethodCall,
    TpyCall, TpyCoerce, TpyLambda, TpyName, TpyFieldAccess, TpyTupleLiteral,
    TpyStarUnpack, TpyNamedExpr,
    TpyNestedDef,
    TpyGeneratorExpression, TpyForEach, TpyWhile,
    TpyComprehensionGenerator,
    LambdaParamSite,
    is_parse_node,
)
from ..diagnostics import (AmbiguousOverloadError, Diagnostic, DiagnosticLevel, SemanticError, Scope,
                           distinct_diagnostics, not_assigned_message)
from ..value_category import (
    CallOperands, ExprTypeOf, binds_owned_value, is_rvalue_source,
    peel_coerce, peel_value_wrappers, protocol_slot,
)
from ..prescan import (
    FactKills, InPlaceWrites, LiteralLocals, bound_names_of, collect_fact_kills,
    local_names_of, loop_bindings_of, walrus_names_of,
)
from .arg_binding import ArgBinding, CallSource, bind
from .call_lends import (
    NO_CALLS, MayLend, escaping_borrow_tuple, frame_operands,
    escaping_borrow_writes, frame_call, key_holds_root, path_holds_root,
)
from .storage_walk import (
    EscapePosition, KeyShape, LoanKey, MarkRequest, Roots, Unkeyed,
    Use, element_index_key, holder_root, loan_key,
    mark_roots, path_key, prefix_loan_key, reads_static_only,
    StorageKey, select_arm_keys, slot_lent_roots, storage_key,
    storage_roots, ternary_operands,
)
from ..storage_trace import StepKind, trace
from .read_binding import ReadKind, resolve_read
from .type_ops import _ASSERT_BINDER_CARRIERS, assert_no_binder_carrier

# Tuple of all pending container types -- use in isinstance checks so adding
# a new container type requires updating only this one constant.
PENDING_CONTAINER_TYPES = (PendingListType, PendingDictType, PendingSetType)


class IndexRelation(Enum):
    """How the element two subscripts of one container name are related."""
    SAME = "same"          # provably the same element
    DISTINCT = "distinct"  # provably different elements
    UNKNOWN = "unknown"    # may be either


def element_index_relation(a: 'tuple[str, int | str] | None',
                           b: 'tuple[str, int | str] | None') -> IndexRelation:
    """The relation between two `element_index_key` answers.

    Equal keys are SAME whichever form they take; two literals that differ
    are DISTINCT. Everything else -- a missing key, a literal against a name,
    two different names -- is UNKNOWN, which warns but must say so.
    """
    if a is None or b is None:
        return IndexRelation.UNKNOWN
    if a == b:
        return IndexRelation.SAME
    if a[0] == "lit" and b[0] == "lit":
        return IndexRelation.DISTINCT
    return IndexRelation.UNKNOWN


def expr_yields_non_null_ptr(expr: TpyExpr, non_null_vars: set[str]) -> bool:
    """Whether evaluating `expr` produces a Ptr value with known non-null provenance.

    Three independent sources, all unified here so consumers (local-init,
    rebind, future return-site / expression-context uses) don't re-enumerate:

    1. Address-taking coercion (`&{e}` -- the `produces_non_null_ptr` flag on
       the Coercion). Covers `p: Ptr[T] = x` and the inheritance / @dynamic
       upcasts. A chain of coercions is walked: any non-address-taking outer
       coercion (e.g. the trivial `Ptr[T] -> Ptr[readonly[T]]`) is transparent
       and provenance is inherited from the inner expression.
    2. Ptr-returning call. Either the call's return type is itself Ptr-typed
       (`take_ptr(x)`, explicit `Ptr(x)` constructor) or the function carries
       the `@value_ptr_coercion` flag (its Ptr param coerces a T arg via `&`).
    3. Read from a name that earlier analysis already marked non-null.
    """
    while isinstance(expr, TpyCoerce):
        if expr.coercion.produces_non_null_ptr:
            return True
        expr = expr.expr
    if isinstance(expr, TpyCall) and expr.args:
        if expr.call_type is not None and expr.call_type.is_pointer():
            return True
        fi = expr.resolved_function_info
        if fi is not None and fi.value_ptr_coercion:
            return True
    if isinstance(expr, TpyName):
        return expr.name in non_null_vars
    return False


def call_param_args(call: TpyExpr) -> 'list[tuple[ParamInfo, TpyExpr]]':
    """Each argument of a resolved call with the parameter it binds --
    positionally, then keywords by name."""
    if not isinstance(call, (TpyCall, TpyMethodCall)):
        return []
    fi = call.resolved_function_info
    if fi is None:
        return []
    by_name = {p.name: p for p in fi.params}
    pairs = [(fi.params[i], a) for i, a in enumerate(call.args)
             if i < len(fi.params)]
    pairs += [(by_name[k], a) for k, a in (call.kwargs or {}).items()
              if k in by_name]
    return pairs


def frame_binding_calls(value: TpyExpr | None
                        ) -> 'list[TpyExpr] | None':
    """The generator or coroutine calls one binding may take its frame from
    -- each operand the value may be (`Trace.leaves`: both arms of a
    ternary, a walrus's value; an and/or select is no frame) when every one
    builds a frame (`frame_call`) -- or None for any other shape, whose
    borrows are not traced."""
    if value is None:
        return None
    calls = ternary_operands(value)
    return (calls if all(frame_call(node) is not None for node in calls)
            else None)


def frame_binding_fact(value: TpyExpr | None, ctx: 'SemanticContext'
                       ) -> 'tuple[frozenset[str | None], bool] | None':
    """What one binding's frame borrows: per operand the frame keeps
    (`frame_operands`), its single proven storage root, or None for a
    temporary; and whether the binding is one plain call. A `*args` pack is
    a temporary only when its elements name more than one root: `packs(a)`
    and `packs(a, a)` root at `a` although the pack array is a temporary of
    the statement (BUGS.md#frame-pack-temp-rooted-at-element). None
    when the shape is not traced -- an operand that borrows storage no
    single root names (a walrus, a borrow-returning call) among them."""
    calls = frame_binding_calls(value)
    if calls is None:
        return None
    # A coerced argument (a list passed as a Span) borrows the storage under
    # the coercion.
    operands = [peel_coerce(e) for c in calls
                for e in frame_operands(c, ctx,
                                          ctx.declared_type) or ()]
    # A recorded fact: a guess about a pending callee is no root.
    may = MayLend(ctx)
    roots: set[str | None] = set()
    for e in operands:
        if reads_static_only(e, may):
            # The frame borrows nothing that can end.
            continue
        root = holder_root(e, may, proven=True)
        if root is None and not is_rvalue_source(ctx, e):
            return None
        roots.add(root)
    if any(_frame_borrows_adapter(c) for c in calls):
        roots.add(None)
    return frozenset(roots), len(calls) == 1 and calls[0] is peel_coerce(value)


def _frame_borrows_adapter(call: TpyExpr) -> bool:
    """A frame that keeps a `@dynamic` protocol parameter by reference
    borrows the adapter the call site wraps its argument in -- a temporary
    of that statement, not the argument."""
    if isinstance(call, TpyGeneratorExpression):
        call = call.frame_creation
    fi = getattr(call, "resolved_function_info", None)
    if fi is None:
        return False
    borrowed = fi.root.return_borrows_from
    return any(0 <= i < len(fi.params) and is_dyn_protocol(unwrap_readonly(
                   unwrap_ref_type(fi.params[i].type)))
               for i in (borrowed or ()))


def record_frame_binding_roots(
        ctx: 'SemanticContext', name: str,
        fact: 'tuple[frozenset[str | None], bool] | None',
        node: TpyExpr | TpyStmt) -> None:
    """Union one binding into the local's per-function fact, and reject the
    shape a generator or async body cannot hold across a suspension: a
    temporary outside a plain call (only a plain call's temporaries are
    lifted into the frame ahead of the local). A frame held across a loop's
    back edge is `loop_frames`'s."""
    fact = _through_stable_loop_vars(ctx, fact)
    ctx.func.frame_binding_nodes.setdefault(name, []).append(node)
    table = ctx.func.frame_local_roots
    if name not in table:
        table[name] = fact
    else:
        old = table[name]
        table[name] = (None if old is None or fact is None
                       else (old[0] | fact[0], old[1] and fact[1]))
    func = ctx.func.current_function
    if fact is None or not (getattr(func, "is_generator", False)
                            or getattr(func, "is_async", False)):
        return
    roots, plain = fact
    if not plain and None in roots:
        raise ctx.error(
            f"cannot bind generator '{name}' from this expression inside a "
            f"generator or async function: it borrows a temporary, which "
            f"lives only until the next yield or await; bind the temporary "
            f"to a name first, or bind each generator with an assignment of "
            f"its own",
            node)


def _through_stable_loop_vars(
        ctx: 'SemanticContext',
        fact: 'tuple[frozenset[str | None], bool] | None'
) -> 'tuple[frozenset[str | None], bool] | None':
    """Read a borrowed loop variable of an enclosing loop over a container
    named by a plain name as that container: the variable refers to one of
    its elements, which stay where they are while the loop moves on, so the
    frame's storage is the container's, and a rebind of that name is one
    the alias-rebind pass sees. A container named by a field keeps the
    variable's own name: anything may replace the field while the frame is
    open (a store after the loop, a callee). So does a variable the loop
    body rebinds."""
    if fact is None:
        return None
    roots, plain = fact
    loops = [lp for lp in reversed(ctx.func.compound_stack)
             if isinstance(lp, TpyForEach)]
    out: set[str | None] = set()
    for root in roots:
        for loop in loops:
            src = loop.iterable
            while isinstance(src, TpyCoerce):
                src = src.expr
            if (root is None or loop.var != root
                    or not isinstance(src, TpyName)
                    or not _stable_loop_source(ctx, loop)
                    or root in loop_bindings_of(ctx.loop_bindings, loop,
                                                ctx.write_summaries).body):
                continue
            root = src.name
        out.add(root)
    return frozenset(out), plain


def _stable_loop_source(ctx: 'SemanticContext', loop: TpyForEach) -> bool:
    """A loop over a container named by a name or a field: its variable
    refers into storage the loop does not rebuild."""
    src = loop.iterable
    while isinstance(src, TpyCoerce):
        src = src.expr
    src_t = ctx.get_expr_type(src)
    src_t = (unwrap_readonly(unwrap_ref_type(src_t))
             if src_t is not None else None)
    return (isinstance(src, (TpyName, TpyFieldAccess))
            and src_t is not None
            and not getattr(src_t, "is_protocol", False)
            and not isinstance(src_t, ConcreteFrameType))


class BorrowKind(Enum):
    """Kind of borrow relationship between a borrower and its storage."""
    ALIAS = "alias"       # whole-container alias (safe through mutations)
    FIELD = "field"       # field-level reference
    ITER = "iter"         # for-loop iterator
    ELEMENT = "element"   # subscript element reference
    PTR = "ptr"           # pointer into storage
    # Possible borrow of unknown shape: the callee's body (and so its
    # return_borrows_from fact) is not analyzed yet, so the bind is assumed
    # to borrow. Gates auto-move of the storage like any borrow, but carries
    # no element/alias semantics -- it must not feed mutation-invalidation
    # warnings or storage-identity (alias) chains.
    OPAQUE = "opaque"


# Restrictiveness order: PTR/ITER/ELEMENT > FIELD/OPAQUE > ALIAS. Used by
# retarget logic to promote a chained borrow to the most-restrictive kind in
# the chain (an ALIAS of an ELEMENT borrower is invalidated by structural
# mutation of the source container) and by FlowFacts borrow merging.
BORROW_KIND_RANK: dict[BorrowKind, int] = {
    BorrowKind.ALIAS: 0,
    BorrowKind.FIELD: 1,
    BorrowKind.OPAQUE: 1,
    BorrowKind.ITER: 2,
    BorrowKind.ELEMENT: 3,
    BorrowKind.PTR: 3,
}

# The kind a binding's loan takes from the shape it was spelled from: a
# subscript loans the ELEMENT, a field access the FIELD, anything else the
# whole storage.
SHAPE_BORROW_KIND: dict[KeyShape, BorrowKind] = {
    KeyShape.ELEMENT: BorrowKind.ELEMENT,
    KeyShape.FIELD: BorrowKind.FIELD,
    KeyShape.WHOLE: BorrowKind.ALIAS,
}

# The kinds a STRUCTURAL mutation (reallocation, insertion, deletion) can
# invalidate: they point INTO the storage, where ALIAS and FIELD name the
# storage itself and survive. OPAQUE is out for its own reason (see its
# definition above): its shape is unknown, so it carries no element or alias
# semantics and must not feed an invalidation warning at all. Spelled once so
# the questions asked of it -- "is anything invalidatable borrowed here"
# (whole-container mutation, slice assignment) and "which element loan does
# this write hit" -- cannot drift apart.
INVALIDATING_BORROW_KINDS: tuple[BorrowKind, ...] = (
    BorrowKind.ITER, BorrowKind.ELEMENT, BorrowKind.PTR)


@dataclass(frozen=True, slots=True)
class LoanInfo:
    """One loan: what shape it has, and whether it is held on an ELEMENT of
    the storage it is filed under rather than on that storage itself. Which
    storage generation it sits in is not tracked here -- `sema.alias_rebind`
    replays the registrations in program order and answers that itself.

    `on_element` is the one hop of the borrowed place the key cannot spell.
    It decides which mutations of the storage clobber the loan: a write into
    a SIBLING element (`rows[j].append(x)`, `rows[j] = ...`) destroys what an
    element loan points into, while a loan on the container itself survives
    it -- `for row in rows: rows[0].append(x)` is sound and must stay quiet.

    `elem_index` is which element, as `element_index_key` spells it. It
    answers the one question the storage key cannot: could the mutated
    element BE the borrowed one. `element_index_relation` decides; a
    DISTINCT answer is no conflict, an UNKNOWN one is a conflict the
    diagnostic must report as possible rather than certain.

    `through_pointer` says the borrower holds what an element of the storage
    POINTS AT (a tuple parameter's borrowed element is a `T*` to the
    caller's object), not a place inside the storage: a write through the
    borrower still writes through the storage, but moving the storage away
    leaves the borrower valid, so the loan does not gate a move of it.

    `source_sites` is the binding site (`FunctionTrackingState.binding_site`)
    the storage's root name resolved to where the loan was TAKEN, one per
    path a merge joined: a write through the borrower climbs to that
    binding, never to whatever the name resolves to at the write. Never
    empty once filed (`BorrowTracker.add_borrow`). Not part of the
    loan's identity: it says which binding the key names, not what the
    loan clobbers.

    `holds_root` is whether a write through the borrower writes the storage
    the loan is filed under: for a member path (`p.cell`), whether it
    writes the path's root (`member_holds_root`, decided where the loan was
    taken, from the root's type THERE -- a narrowed `Optional` or `Union`
    root included; None: not decided at the loan, so the climb asks the
    declared type); for a name, True unless the loan's receiver is one the
    call grants no write through (`LendSource.grants_write` False: a getter
    whose declaration hands out nothing writable of it, `getter_holds_root`,
    a readonly or `@pure` callee, a generator or coroutine frame).
    """
    kind: BorrowKind
    on_element: bool = False
    elem_index: tuple[str, int | str] | None = None
    through_pointer: bool = False
    source_sites: tuple[object, ...] = field(default=(), compare=False)
    holds_root: bool | None = None


def _loan_mutation_warning(place: str | StorageKey, cause: str, *,
                           iterating: bool,
                           certain: bool = True) -> str:
    """The text of the borrow-invalidation warning for a mutation of ``place``.

    One speller behind every site (a mutating method on a container or on
    an element receiver, element assignment, element and name aug-assign,
    slice and field assignment, `del`), so the branches -- an iteration in
    progress versus any other live borrow -- can only be worded one way.
    ``cause`` is what performed the mutation, already quoted where it is a
    source spelling ("'append'", "'+='", "element assignment").

    Sites never call it: they go through `storage_loan_mutation_warning`
    (a write to the whole storage) or `element_loan_mutation_warning` (a
    write into an element), which derive ``iterating`` and ``certain``
    from the tracker, so no site can pass its own answer.

    ``iterating`` is whether the loan's HOLDER is a running iterator
    (`IterHolder`), never its kind: a named handle holds ITER loans too, and
    `combine_loan_info` hands an iterator's loan a higher-ranked kind when a
    rebind retargets it upstream.

    ``certain`` is False when the mutated place only MAY be the borrowed one
    (`IndexRelation.UNKNOWN`). The warning still fires -- the program may be
    wrong -- but it may not claim the mutation hits the borrowed element,
    since that is exactly what was not proven. Only the element-hop callers
    pass it. The fourth wording (a named holder, uncertain index) needs a
    named element loan, which a generator expression bound to a name
    (`frame_capture_loans`) and a call result over an element
    (`e = enumerate(ll[i])`, `call_loans`) file.
    """
    if iterating:
        if certain:
            return (f"Mutation of '{place}' while iterating over it"
                    f" ({cause} invalidates the iterator)")
        return (f"Mutation of '{place}' may hit the element being iterated"
                f" ({cause} may invalidate the iterator)")
    if certain:
        return (f"Mutation of '{place}' while borrowed"
                f" ({cause} may invalidate references)")
    return (f"Mutation of '{place}' may hit a borrowed element"
            f" ({cause} may invalidate references)")


class ParentInitCall(NamedTuple):
    """A constructor statement calling a parent's `__init__`
    (`SemanticContext.parent_init_call`): the direct base of the child it
    initializes (None when no direct base does) and the call's arguments,
    the receiver not among them."""
    base: 'TpyType | None'
    args: 'Sequence[TpyExpr]'


class ElementHit(NamedTuple):
    """An `element_hop_loan` answer: the loan a write into an element may
    clobber, who holds it, and how sure the hit is."""
    holder: Holder
    loan: LoanInfo
    relation: IndexRelation

    @property
    def iterating(self) -> bool:
        return isinstance(self.holder, IterHolder)

    @property
    def certain(self) -> bool:
        return self.relation is IndexRelation.SAME


def element_loan_mutation_warning(
        place: str | StorageKey, cause: str, hit: ElementHit) -> str:
    """`_loan_mutation_warning` worded from an `element_hop_loan` answer.

    Which of the four wordings an element hop takes is a property of the
    hit, not of the mutating statement, so the mapping lives next to the
    speller instead of at each write site: a site that re-derived it could
    claim an iteration for a named holder, or claim certainty the index
    relation did not prove.
    """
    return _loan_mutation_warning(place, cause, iterating=hit.iterating,
                                  certain=hit.certain)


def storage_loan_mutation_warning(
        bt: BorrowTracker, storage: StorageKey, cause: str) -> str:
    """`_loan_mutation_warning` for a write to the whole of ``storage``,
    worded from the loans the tracker holds on it: "while iterating" when a
    running iterator (`BorrowTracker.has_iter_borrow`) is among them, the
    borrowed wording otherwise. Always certain -- the write hits the whole
    storage, whichever place inside it a loan points at.
    """
    return _loan_mutation_warning(storage, cause,
                                  iterating=bt.has_iter_borrow(storage))


def combine_loan_info(a: LoanInfo, b: LoanInfo) -> LoanInfo:
    """The more dangerous of two loans on the same (storage, borrower) pair,
    by BORROW_KIND_RANK. `a` wins a rank tie, which is what both callers --
    a branch-merge dedup and a retarget onto an existing loan -- want.
    """
    winner = (b if BORROW_KIND_RANK[b.kind] > BORROW_KIND_RANK[a.kind]
              else a)
    # The element hop is a property of the PLACE, not of the kind, so it
    # survives whichever kind wins: one of the two loans points into an
    # element, and the merged loan is clobbered by everything either was.
    # For the same reason the merged loan may name an element only when the
    # legs that point into an element named the same one; otherwise it stands
    # for two places and must answer with no index at all. A leg on the whole
    # container (an ITER loan without the hop, an ALIAS) makes no element
    # claim and leaves the index alone; an ELEMENT or PTR leg points into an
    # element it does not index, so it keeps the merged index unknown. So a
    # merged element loan can carry any kind and no index: every consumer of
    # `on_element` must handle an UNKNOWN index relation whatever the kind
    # says.
    on_element = a.on_element or b.on_element
    indices = {leg.elem_index for leg in (a, b)
               if leg.on_element or leg.kind in (BorrowKind.ELEMENT, BorrowKind.PTR)}
    elem_index = indices.pop() if len(indices) == 1 else None
    # A leg into the storage itself pins it, whichever leg wins.
    through_pointer = a.through_pointer and b.through_pointer
    sites = union_sites(a.source_sites, b.source_sites)
    # Either leg may be the live one, so the merged loan writes the root
    # when either does.
    holds = holds_either(a.holds_root, b.holds_root)
    if (on_element != winner.on_element or elem_index != winner.elem_index
            or through_pointer != winner.through_pointer
            or len(sites) != len(winner.source_sites)
            or holds is not winner.holds_root):
        winner = replace(winner, on_element=on_element, elem_index=elem_index,
                         through_pointer=through_pointer, source_sites=sites,
                         holds_root=holds)
    return winner


def holds_either(a: bool | None, b: bool | None) -> bool | None:
    """The join of two `LoanInfo.holds_root` answers for paths either of
    which may be live: True when one holds, False when neither does, else
    undecided (None)."""
    if a is True or b is True:
        return True
    if a is False and b is False:
        return False
    return None


def holds_both(a: bool | None, b: bool | None) -> bool | None:
    """The serial composition of two `holds_root` answers (a loan reached
    through another): the chain writes its root only when every hop does."""
    if a is False or b is False:
        return False
    if a is True and b is True:
        return True
    return None


def union_sites(a: tuple[object, ...], b: tuple[object, ...]
                ) -> tuple[object, ...]:
    """`a` then each binding site of `b` not already in it, by identity."""
    extra = tuple(s for s in b if not any(s is t for t in a))
    return a + extra if extra else a


class BorrowTracker:
    """Tracks borrow relationships between variables for mutation safety.

    Manages which variables borrow storage from other variables, enabling
    conflict detection when borrowed storage is mutated.

    Loans live in one record per ``(storage, borrower)`` pair, indexed by
    storage because nearly every query asks "who borrows this name".

    Note: string view source tracking (str_source_borrows) and loop binding
    writes (`binding_writes`) remain on SemanticContext since they
    reference string deduction and loop optimization state respectively.
    TODO: consider unifying all borrow-like tracking here if a broader
    "deferred type tracking" system emerges.
    """

    __slots__ = ('loans', 'current_stmt', 'stmt_loans', 'binder_of')

    def __init__(self) -> None:
        self.loans: dict[StorageKey, dict[Holder, LoanInfo]] = {}
        # What a name read here resolves to (`FunctionTrackingState.
        # binding_site`), stamped on every loan as its `source_sites`; None
        # for a tracker no function state owns.
        self.binder_of: 'Callable[[str], object] | None' = None
        # The statement sema is analyzing (set by the statement dispatcher),
        # and every loan registered while it was current, as
        # (storage key, holder, LoanInfo) per statement -- what the
        # alias-rebind storage pass replays in program order after the walk.
        self.current_stmt: 'TpyStmt | None' = None
        self.stmt_loans: IdentityMap = IdentityMap()

    def reset(self) -> None:
        """Clear all borrow state (called between function analyses)."""
        self.loans.clear()
        self.current_stmt = None
        self.stmt_loans.clear()

    def add_borrow(self, storage: StorageKey, borrower: Holder,
                   kind: BorrowKind = BorrowKind.ALIAS,
                   *, on_element: bool = False,
                   elem_index: 'tuple[str, int | str] | None' = None,
                   merge: bool = False, through_pointer: bool = False,
                   holds_root: bool | None = None) -> None:
        """Record that ``borrower`` borrows from ``storage`` (or, with
        ``on_element``, from the element ``elem_index`` of it; with
        ``through_pointer``, from what that element points at; with
        ``holds_root``, whether a write through it writes a member key's
        root -- `LoanInfo.holds_root`).

        The sites that set ``on_element`` directly are the ones whose
        source is an element read: the for-each ITER registration, a
        generator expression's captures (`frame_capture_loans`) and a call
        lending an element operand (`call_loans`: `enumerate(ll[0])`,
        `zip(ll[0], ll[1])`). A loan also acquires the hop through
        `combine_loan_info`, which carries it onto whichever kind wins a
        merge, so an ELEMENT or PTR loan can be on an element too, and with
        no index when the merged legs named different ones.

        With ``merge``, a loan the borrower already holds on the storage is
        combined with the new one (`combine_loan_info`) rather than replaced,
        so a weaker loan never downgrades a stronger one.
        """
        assert isinstance(storage, StorageKey), storage
        loan = LoanInfo(kind, on_element, elem_index, through_pointer,
                        (self.site_of(storage.root),),
                        holds_root if storage.members or holds_root is not None
                        else True)
        holders = self.loans.setdefault(storage, {})
        if merge and borrower in holders:
            loan = combine_loan_info(holders[borrower], loan)
        holders[borrower] = loan
        if self.current_stmt is not None:
            self.stmt_loans.setdefault(self.current_stmt, []).append(
                (storage, borrower, loan))

    def remove_borrower(self, borrower: Holder) -> None:
        """Remove all borrows held by ``borrower`` (e.g. on reassignment)."""
        to_clean: list[StorageKey] = []
        for storage, holders in self.loans.items():
            if holders.pop(borrower, None) is not None and not holders:
                to_clean.append(storage)
        for storage in to_clean:
            del self.loans[storage]

    def rebind_borrower(self, borrower: str, value: TpyExpr | None) -> None:
        """Release old binding loans unless the binding retains itself."""
        if isinstance(value, TpyName) and value.name == borrower:
            return
        self.retarget_storage_borrows(borrower)
        self.remove_borrower(borrower)

    def retarget_storage_borrows(self, name: str) -> None:
        """Reassignment of ``name``: retarget its storage's borrowers to the
        upstream source.

        The reassigned variable is generated as a ``T*`` pointer-local in C++,
        so any borrower like ``view = name`` aliases whatever ``name``
        currently points into. After the reassignment we want chains to keep
        tracking the original container, not break silently.

        The retargeted borrow kind is the most-restrictive in the chain
        (PTR/ITER/ELEMENT > FIELD > ALIAS): an ALIAS of an ELEMENT borrower
        is still invalidated by structural mutation of the source container.

        Field-path borrows (``name.*``) refer to the old object's fields
        and are dropped unconditionally -- the variable will be rebound to a
        different object, so those paths are unreachable.

        If ``name`` itself was not borrowing anything (no upstream chain),
        its borrowers had nowhere to retarget to and are dropped.
        """
        upstream = self.borrow_source(name)
        up_loan = self.loans.get(upstream, {}).get(name) if upstream else None

        holders = self.loans.pop(StorageKey.of_name(name), None)
        if holders and up_loan is not None and upstream is not None:
            for b, child in holders.items():
                # The retargeted loan reaches the upstream object THROUGH the
                # rebound name, so it is at least as clobberable as either leg.
                # It names the upstream binding `name`'s own loan named.
                chained = replace(combine_loan_info(child, up_loan),
                                  source_sites=up_loan.source_sites,
                                  holds_root=holds_both(child.holds_root,
                                                        up_loan.holds_root))
                # An OPAQUE borrow has no element/alias shape to promote:
                # rank-promoting it into the invalidating set would mint
                # exactly the mutation warnings the kind exists to avoid.
                if child.kind is BorrowKind.OPAQUE:
                    chained = LoanInfo(BorrowKind.OPAQUE,
                                       source_sites=up_loan.source_sites,
                                       holds_root=chained.holds_root)
                existing = self.loans.get(upstream, {}).get(b)
                if existing is not None:
                    chained = combine_loan_info(existing, chained)
                self.loans.setdefault(upstream, {})[b] = chained

        # Field-path borrows (name.X) are dropped: the variable rebinds to
        # a different object, so member-path borrows are unreachable.
        for k in [k for k in self.loans if k.root == name and k.members]:
            del self.loans[k]

    def has_iter_borrow(self, storage: StorageKey) -> bool:
        """Check if a storage is borrowed by a running loop or
        comprehension iterator."""
        return any(isinstance(b, IterHolder)
                   for b in self.loans.get(storage, {}))

    def has_element_borrow(self, storage: StorageKey) -> bool:
        """Check if a variable has element-level or iterator borrows.

        Returns True for borrows that can be invalidated by structural
        mutations (reallocation, insertion, deletion). Returns False for
        whole-container alias borrows which are safe through mutations.
        """
        return any(loan.kind in INVALIDATING_BORROW_KINDS
                   for loan in self.loans.get(storage, {}).values())

    def element_hop_loan(
            self, storage: StorageKey,
            index: 'tuple[str, int | str] | None' = None
    ) -> ElementHit | None:
        """The invalidating loan held on an element of ``storage`` that the
        element ``index`` may BE, with its holder and how sure that is.

        A write into the borrowed element of ``storage`` -- replacing it, or
        calling a reallocating method on it -- destroys what such a loan
        points into. ``index`` is the mutated element's `element_index_key`;
        a DISTINCT relation is no conflict and is skipped, and the returned
        relation (SAME or UNKNOWN) is what the diagnostic must not overstate.
        A loan on ``storage`` ITSELF is not returned; it survives an element
        write, which is why the plain `has_element_borrow` answer cannot
        stand in.

        Of several matching loans the strongest is the answer: a certain hit
        over a possible one, then an iterator's (the iteration it breaks)
        over a named holder's -- never whichever was filed first.
        """
        best: ElementHit | None = None
        for holder, loan in self.loans.get(storage, {}).items():
            if loan.on_element and loan.kind in INVALIDATING_BORROW_KINDS:
                rel = element_index_relation(loan.elem_index, index)
                if rel is IndexRelation.DISTINCT:
                    continue
                hit = ElementHit(holder, loan, rel)
                if best is None or ((hit.certain, hit.iterating)
                                    > (best.certain, best.iterating)):
                    best = hit
        return best

    def has_borrow_of_kinds(self, storage: StorageKey,
                            kinds: tuple[BorrowKind, ...]) -> bool:
        """Check if any borrower of storage has one of the given borrow kinds."""
        return any(loan.kind in kinds
                   for loan in self.loans.get(storage, {}).values())

    def has_borrowers_outside(self, name: str, known_aliases: set[str]) -> bool:
        """Any borrower of ``name``'s storage (its member paths included)
        not in ``known_aliases``. Bind-based aliases are modeled by
        last-use liveness itself (with dead-alias precision); every other
        borrower -- call-result borrows recorded from return_borrows_from,
        a running iterator (`IterHolder`) -- is invisible to liveness, so
        moving ``name`` is unsound while one exists. The iterator loan
        expires with its loop, so a consume after the loop (and the loop's
        own consuming-iteration decision, taken there) is not gated by it.

        Liveness sees a known alias only as a name, not what borrows through
        it (`ys = xs; for x in ys:` files the loan on `ys`), so the known
        aliases' own borrowers are asked too. A loan held through a
        pointer element (`LoanInfo.through_pointer`) is not on the storage.
        """
        return not self.borrowers_of(name) <= known_aliases

    def borrowers_of(self, name: str) -> set[Holder]:
        """Every holder that points into ``name``'s storage (its member paths
        included), directly or through another borrower."""
        found: set[Holder] = set()
        todo: list[Holder] = [name]
        while todo:
            current = todo.pop()
            for key, holders in self.loans.items():
                if key.root != current:
                    continue
                for b, loan in holders.items():
                    if not loan.through_pointer and b not in found:
                        found.add(b)
                        todo.append(b)
        return found

    def effective_storage(self, name: str) -> StorageKey:
        """Resolve alias chains to find the underlying storage.

        If ``name`` is an alias of another variable, follows the chain
        (e.g. b -> a -> items) and returns the root storage.  Returns
        ``name`` itself when it is not an alias borrower.
        """
        key = StorageKey.of_name(name)
        visited: set[StorageKey] = {key}
        # A member path borrows nothing: the chain ends at one.
        current: str | None = name
        while current is not None:
            found = None
            for storage, holders in self.loans.items():
                loan = holders.get(current)
                if loan is not None and loan.kind is BorrowKind.ALIAS:
                    found = storage
                    break
            if found is None or found in visited:
                break
            visited.add(found)
            key = found
            current = found.as_name()
        return key

    def resolve_obj_storage(self, obj: TpyExpr) -> StorageKey | None:
        """The storage key a mutation target's OBJECT is filed under.

        A bare name goes through the alias chain; a one-hop field path is its
        own key, since field paths are never aliased in the tracker. One
        answer for every caller that has to turn a receiver into a loan key --
        a second spelling of it drifts from the alias resolution.
        """
        if isinstance(obj, TpyName):
            return self.effective_storage(obj.name)
        return storage_key(obj)

    def borrow_kind_of(self, name: str) -> 'BorrowKind | None':
        """Return the kind of borrow that 'name' holds, or None if not a borrower."""
        for holders in self.loans.values():
            loan = holders.get(name)
            if loan is not None:
                return loan.kind
        return None

    def borrow_source(self, name: str) -> StorageKey | None:
        """Return the direct borrow source of name (any borrow kind), or None.

        Unlike effective_storage (ALIAS-only), this finds the container for
        ITER/ELEMENT/FIELD/PTR borrows too -- used to trace loop-var addresses
        back to the source container.
        """
        for storage, holders in self.loans.items():
            if name in holders:
                return storage
        return None

    def all_storage_through_borrows(self, name: str, *,
                                    proven_only: bool = False,
                                    cross_handles: bool = True
                                    ) -> list[StorageKey]:
        """Every ultimate storage `name` can alias, following ALL borrow chains
        (ALIAS + ELEMENT + FIELD + PTR + OPAQUE), nearest chain first.

        Unlike effective_storage (ALIAS-only), this traverses the full chain,
        so a write through an element ref traces back to its source param:
        w ALIAS-borrows v, v ELEMENT-borrows items -> [items].

        A binding usually holds ONE loan and yields one root. A RE-SEATED one
        holds a loan per source (a `match` capture a nested match rebinds, an
        alias reassigned from a second container) and a use of it reaches
        whichever is live, so every consumer that attributes a use back to
        storage needs all of them, not the one that happens to come first.

        A root is a REACHABLE node that has no source of its own -- the
        has-sources test must not be filtered by `visited`, or two loan paths
        converging on one already-expanded node would report the intermediate
        alias as a root and hand an ALL-roots consumer a name that is not
        storage at all. `visited` therefore gates only re-expansion.

        Depth-first in loan-registration order, so the head of the list is the
        nearest chain's root. Empty when `name` borrows nothing, and also when
        every reachable node sits on a cycle (no node without sources) -- both
        leave the answer to the caller's `roots_or_self` fallback.

        `proven_only` leaves OPAQUE loans out: they stand for a callee whose
        borrow fact does not exist yet, so a consumer RECORDING a fact of its
        own from the walk would bake the assumption in for good. Each
        reachable node is expanded once and an expansion scans the edge set,
        so O(V*E) in the per-function borrow graph, iterative (no recursion
        depth tied to chain length).

        `cross_handles=False` stops at an ITER loan -- a HANDLE into the
        storage (an iterator object bound off `zip(xs, ys)`, a generator
        frame): what happens to the handle itself (an advance) is not a
        write into what it points at, so a consumer attributing a mutation
        OF a name, rather than one THROUGH it, must not climb past one. The
        handle is then a dead end, never a root.
        """
        sited = self.sited_storage_through_borrows(
            name, proven_only=proven_only, cross_handles=cross_handles)
        return list(dict.fromkeys(s.key for s in sited))

    def sited_storage_through_borrows(
            self, name: str, *, proven_only: bool = False,
            cross_handles: bool = True) -> list[SitedKey]:
        """`all_storage_through_borrows`, one entry per binding site a
        root's name resolved to where the loans reaching it were taken
        (`LoanInfo.source_sites`), each carrying what those loans say of it:
        `holds`, whether a write through `name` writes it -- every loan on a
        path must (`holds_both`), and any path may be the live one
        (`holds_either`) -- and `via_handle`, whether every path to it
        crosses a HANDLE loan (an ITER loan, which only `cross_handles`
        crosses)."""
        start = StorageKey.of_name(name)
        # A node is expanded once per (handle, holds) state: a root reached
        # across a handle, or through a loan that writes nothing of it, may
        # still be reached around it. `holds` composes along a path (every
        # hop must write its source) and joins across paths.
        State = tuple[StorageKey, bool, 'bool | None']
        visited: set[State] = {(start, False, True)}
        roots: dict[StorageKey, bool] = {}
        sites: dict[StorageKey, tuple[object, ...]] = {}
        holds: dict[StorageKey, bool | None] = {}
        stack: list[State] = [(start, False, True)]
        while stack:
            current, crossed, path_holds = stack.pop()
            # A member path borrows nothing: it is always a root.
            holder = current.as_name()
            sources = [] if holder is None else [
                storage for storage, holders in self.loans.items()
                if holder in holders
                and not (proven_only
                         and holders[holder].kind is BorrowKind.OPAQUE)]
            if not sources:
                if current != start:
                    roots[current] = roots.get(current, True) and crossed
                    holds[current] = (holds_either(holds[current], path_holds)
                                      if current in holds else path_holds)
                continue
            if not cross_handles:
                sources = [src for src in sources
                           if self.loans[src][holder].kind is not BorrowKind.ITER]
            for src in sources:
                sites[src] = union_sites(sites.get(src, ()),
                                         self.loans[src][holder].source_sites)
            for src in reversed(sources):
                loan = self.loans[src][holder]
                state = (src, crossed or loan.kind is BorrowKind.ITER,
                         holds_both(path_holds, loan.holds_root))
                if state not in visited:
                    visited.add(state)
                    stack.append(state)
        return [SitedKey(root, site, holds[root], handle)
                for root, handle in roots.items()
                for site in sites.get(root, ())]

    def site_of(self, name: str) -> object:
        """The binding site `name` names here (`binder_of`), or None (a
        parameter or a local) for a tracker no function state owns."""
        return self.binder_of(name) if self.binder_of is not None else None

    def storage_roots_or_self(self, name: str, *,
                              cross_handles: bool = True
                              ) -> list[StorageKey]:
        """`all_storage_through_borrows`, falling back to `[name]` when the
        name borrows nothing (or resolves to nothing) -- so a consumer that
        must name SOME storage for every binding gets one answer shape."""
        return (self.all_storage_through_borrows(name, cross_handles=cross_handles)
                or [StorageKey.of_name(name)])

    def canonical_key(self, key: StorageKey) -> StorageKey:
        """``key`` re-rooted at the storage its root borrows from.

        One buffer must have ONE key. After ``m = o.mid``, ``m.inner.tag`` and
        ``o.mid.inner.tag`` name the same field, and the prefix match that demotes
        a view sees them as one only when both are spelled from real storage.
        """
        srcs = self.all_storage_through_borrows(key.root)
        return key.rebase(srcs[0]) if srcs else key

    def freeze(self) -> frozenset[tuple[StorageKey, Holder, LoanInfo]]:
        """Snapshot loan state as immutable triples for flow analysis."""
        return frozenset(
            (storage, borrower, loan)
            for storage, holders in self.loans.items()
            for borrower, loan in holders.items()
        )

    def restore_from_frozen(
            self, triples: frozenset[tuple[StorageKey, Holder, LoanInfo]]) -> None:
        """Restore loan state from a frozen snapshot."""
        self.loans.clear()
        for storage, borrower, loan in triples:
            self.loans.setdefault(storage, {})[borrower] = loan


def ephemeral_borrow_root(ctx: 'SemanticContext',
                          expr: 'TpyExpr | None') -> str | None:
    """Return the ephemeral-borrow var name `expr` reads from, else None.

    A bare ephemeral name, a walrus handing one out, a select picking one,
    or a field/subscript chain rooted in one (storing `x.field` retains a
    borrow into the same stale slot): the HOLDER climb, following no call
    (`NO_CALLS`) -- a `.clone()` / copy-producing call breaks the borrow,
    and an escape through a lending call is left to MIR
    (BUGS.md#ephemeral-step-through-lending-call-unchecked).
    """
    if expr is None:
        return None
    lit = peel_coerce(expr)
    if isinstance(lit, TpyTupleLiteral):
        # A tuple holds each reference leaf as its scalar would; a
        # value-typed element (`(p.n, 1)`) is a copy and roots nothing.
        for elem in lit.elements:
            et = ctx.get_expr_type(elem)
            if et is not None and et.is_value_type():
                continue
            name = ephemeral_borrow_root(ctx, elem)
            if name is not None:
                return name
        return None
    ephemeral_vars = ctx.func.ephemeral_borrow_vars
    # A ternary reads from whichever arm is taken -- ephemeral if either is.
    for place in storage_roots(expr, Use.HOLDER, None, NO_CALLS).places:
        if place.name in ephemeral_vars:
            return place.name
    return None


def ephemeral_escape_error(ctx: 'SemanticContext', what: str, name: str,
                           expr: 'TpyExpr | None') -> Exception:
    """The rejection of retaining ephemeral borrow `name` past its step."""
    return ctx.error(
        f"Cannot {what} '{name}': it borrows an element of a generator / "
        f"iterator, valid only for the current iteration step (the producer "
        f"reuses its frame slot on the next step). Copy it out first "
        f"(`{name}.clone()` for a @nocopy type, otherwise a plain copy).",
        expr,
    )


def register_binding_borrow(ctx: 'SemanticContext', name: Holder,
                            source: 'BindingSource', *,
                            pointee_keyed: bool) -> None:
    """Register `name` as a borrower of the storage its binding `source`
    reads, with the kind taken from the source's shape (see
    `_register_source_borrow`). Shared by every binding of a name.
    `pointee_keyed`: the binding's call-result loans name the storage a
    pointee step reads (`BindingCallLoans.pointee_keyed`)."""
    _register_source_borrow(ctx, name, source.value, kind=None,
                            binding=source, pointee_keyed=pointee_keyed)


def register_capture_alias_borrow(ctx: 'SemanticContext', name: str,
                                  subject_expr: TpyExpr, *,
                                  pointee_keyed: bool) -> None:
    """Register a `match`-arm capture as a borrower of the matched storage,
    for mutation ATTRIBUTION only.

    A write through the capture has to climb back to the subject's root, and
    `mark_param_mutated`'s climb reads the borrow graph -- so the loan has to
    be in it, or a mutated param keeps its non-mutating verdict. The kind is
    forced to OPAQUE rather than taken from the subject shape (FIELD/ELEMENT,
    which is what the sibling `register_binding_borrow` picks): the
    dangling-binding hazard of a field/element subject is owned by the
    arm-scoped `_warn_arm_subject_mutation`, so handing the same loan to the
    extent-blind invalidation warnings reports the hazard a second time inside
    the arm and a spurious third time for a legitimate mutation AFTER the
    match, where the binding is dead but the loan is not (docs/IR_DESIGN.md,
    extent-scoped loans).
    """
    _register_source_borrow(ctx, name, subject_expr, kind=BorrowKind.OPAQUE,
                            pointee_keyed=pointee_keyed)


def _register_source_borrow(ctx: 'SemanticContext', name: Holder,
                            source_expr: TpyExpr,
                            kind: BorrowKind | None, *,
                            pointee_keyed: bool,
                            binding: 'BindingSource | None' = None) -> None:
    """Register `name` as a borrower of `source_expr`'s storage root. A
    `binding` of an element of `source_expr` (its `path`) borrows as that
    element's read `t[i]` does: an ELEMENT loan, naming the element off a
    tuple place.

    `kind=None` takes the kind from the init shape (ELEMENT / FIELD /
    ALIAS); a caller that passes a kind forces it, because it wants the
    loan recorded without the init shape's invalidation semantics.

    A self-assignment (t = t) aliases nothing new; registering it would put
    a self-edge in the borrow graph. A ternary registers one loan per arm
    (`select_arm_keys`, the strongest kind per key; an arm too deep to key
    its longest keyable prefix): either arm can be the live borrow. A path
    too deep to key (`outer.inner[i]`) borrows its longest keyable prefix.

    Nothing with a loan is marked mutated here: a read-only alias must not
    force its source mutable. A source that files no loan (an and/or
    select) has nothing to carry a deferred credit, so its roots are marked
    at once. A write through the borrower climbs the loan
    (`storage_climb`), which says, for a member path, whether that write
    writes the path's root (`LoanInfo.holds_root`, decided here from the
    source as spelled -- a narrowed root's type included).
    """
    bt = ctx.func.borrow_tracker
    registry = ctx.registry
    type_of = ctx.get_expr_type
    path = binding.path if binding is not None else ()
    forced = kind is not None
    if path:
        kind = kind or BorrowKind.ELEMENT

    def holds(key: StorageKey, node: TpyExpr) -> bool | None:
        return (path_holds_root(registry, node, type_of) if key.members
                else None)

    def file_member_loan(lk: LoanKey, node: TpyExpr,
                         loan_kind: BorrowKind | None,
                         path: TpyExpr | None = None) -> None:
        # The storage `lk` keys holds the member `node` reaches. A container
        # element's member (`hs[0].p`) lives in the element, so its loan is
        # the element's, on that element: a reallocating method on the
        # element or a store into it clobbers it, as it clobbers an element
        # read's loan.
        if lk.key.as_name() == name:
            return
        elem = lk.index is not None
        kind_ = loan_kind or (BorrowKind.ELEMENT if elem
                              else BorrowKind.FIELD)
        on_elem = elem and kind_ is BorrowKind.ELEMENT
        bt.add_borrow(lk.key, name, kind_, merge=True, on_element=on_elem,
                      elem_index=(element_index_key(lk.index.index)
                                  if on_elem else None),
                      holds_root=path_holds_root(registry, path or node,
                                                 type_of))

    def add_prefix(node: TpyExpr, loan_kind: BorrowKind | None) -> None:
        # A path too deep to key (`o.inner.xs`) still borrows its longest
        # keyable prefix: a later move or write of the prefix must see it.
        prefix = prefix_loan_key(node, type_of, MayLend(ctx))
        if prefix is None:
            # No loan carries a deferred credit (an and/or select,
            # BUGS.md#select-or-arm-unkeyed): the roots are marked now. A
            # path past a handle (`self._p.first`) has no PLACE root here:
            # what the handle points at is not its holder's.
            mark_roots(ctx, storage_roots(node, Use.PLACE, type_of,
                                          MayLend(ctx)), MarkRequest())
        else:
            file_member_loan(prefix, node, loan_kind)

    def add_member_prefix(node: TpyExpr, loan_kind: BorrowKind | None,
                          path: TpyExpr) -> None:
        # `node` holds the member `path` reaches: its own key when it has
        # one, else its longest prefix -- only where `path`'s storage is
        # that key's (`prefix_loan_key`'s rule: past a handle, what it
        # points at is not its holder's).
        roots = storage_roots(path, Use.POINTEE, type_of, MayLend(ctx)).names
        nk = loan_key(node)
        if nk is Unkeyed.UNPLACEABLE:
            nk = prefix_loan_key(node, type_of, MayLend(ctx))
        if isinstance(nk, LoanKey) and nk.key.root in roots:
            file_member_loan(nk, node, loan_kind, path)
        else:
            # No loan carries a deferred credit: the roots are marked now.
            mark_roots(ctx, storage_roots(path, Use.PLACE, type_of,
                                          MayLend(ctx)), MarkRequest())

    arm_keys = select_arm_keys(source_expr)
    if arm_keys is not None:
        strongest: dict[StorageKey, BorrowKind] = {}
        arm_holds: dict[StorageKey, bool | None] = {}
        for arm in arm_keys:
            arm_kind = SHAPE_BORROW_KIND[arm.shape]
            prev = strongest.get(arm.key)
            if prev is None or BORROW_KIND_RANK[arm_kind] > BORROW_KIND_RANK[prev]:
                strongest[arm.key] = arm_kind
            here = holds(arm.key, arm.node)
            arm_holds[arm.key] = (holds_either(arm_holds[arm.key], here)
                                  if arm.key in arm_holds else here)
        for key, arm_kind in strongest.items():
            if key.as_name() != name:
                bt.add_borrow(key, name, kind or arm_kind,
                              holds_root=arm_holds[key])
        for arm, _ in trace(source_expr).leaves(ternary_only=True):
            if loan_key(arm.node_at(0)) is Unkeyed.UNPLACEABLE:
                add_prefix(arm.node_at(0), kind)
        return
    lk = loan_key(source_expr)
    if lk is Unkeyed.NOT_A_PLACE:
        # A call result's loans are the call's (`register_call_result_borrow`).
        return
    if lk is Unkeyed.UNPLACEABLE:
        if pointee_keyed:
            # A member read through a pointer a call hands back (`ptr(p).o`)
            # borrows what that call's operands lend, filed with the call
            # result's loans (`register_call_result_borrow`), as its
            # reference twin `ref(p).o` is.
            return
        t = trace(source_expr)
        if t.steps and isinstance(t.end, TpyIfExpr):
            # A member of what a select picks (`(hs[0] if c else hs[1]).p`)
            # lives in either arm: each arm is the member's prefix.
            for arm, j in t.leaves(len(t.steps), ternary_only=True):
                add_member_prefix(arm.node_at(j), kind, source_expr)
            return
        add_prefix(source_expr, kind)
        return
    if lk.key.as_name() == name:
        return
    if forced:
        assert kind is not None
        bt.add_borrow(lk.key, name, kind, holds_root=holds(lk.key, lk.node))
        return
    init_kind = kind or SHAPE_BORROW_KIND[lk.shape]
    # A tuple's elements are distinct objects, owned or borrowed one by one,
    # so the loan names the element the binding points into: element
    # `path[0]` of a tuple place; an element of a container's element names
    # none of the key's.
    if path:
        elem_index = (("lit", path[0]) if lk.shape is not KeyShape.ELEMENT
                      else None)
    else:
        obj_t = (ctx.get_expr_type(lk.index.obj) if lk.index is not None
                 else None)
        elem_index = (element_index_key(lk.index.index)
                      if obj_t is not None and isinstance(
                          unwrap_readonly(unwrap_ref_type(obj_t)), TupleType)
                      else None)
    bt.add_borrow(lk.key, name, init_kind, elem_index=elem_index,
                  holds_root=holds(lk.key, lk.node))


def holds_generator_object(t: 'TpyType | None') -> bool:
    return t is not None and isinstance(
        unwrap_readonly(unwrap_ref_type(t)), ConcreteGenType)


def holds_frame_object(t: 'TpyType | None') -> bool:
    """A local holding a generator or coroutine object -- a concrete frame,
    or a coroutine erased behind `Cancellable` -- whose frame may borrow
    storage for as long as the object lives."""
    if t is None:
        return False
    inner = unwrap_readonly(unwrap_ref_type(t))
    if isinstance(inner, OwnType):
        inner = unwrap_readonly(inner.wrapped)
    return (isinstance(inner, ConcreteFrameType)
            or (isinstance(inner, NominalType)
                and inner.qualified_name() == qnames.CANCELLABLE))


def note_owned_local(ctx: 'SemanticContext', name: str,
                     var_type: 'TpyType | None') -> None:
    """Record that `name` owns the object it was bound to, so its last
    use may move it. A generator object never counts: its frame may have
    started by its last use, and a started frame cannot move (a second
    name aliases it instead). The local still owns the frame
    (`owned_generator_locals`)."""
    if holds_generator_object(var_type):
        ctx.func.owned_locals.discard(name)
        ctx.func.owned_generator_locals.add(name)
        return
    ctx.func.owned_locals.add(name)
    ctx.func.ever_owned_locals.add(name)


def binds_value_copy(var_type: 'TpyType | None') -> bool:
    """Whether a local of `var_type` holds its own copy of what it is bound
    from rather than a borrow of that storage."""
    return var_type is not None and unwrap_readonly(var_type).is_value_type()


def record_stmt_borrow_binding(ctx: 'SemanticContext', name: str,
                               var_type: 'TpyType | None',
                               source: 'BindingSource') -> None:
    """Record a statement-level (var-decl / assign / walrus / unpack target /
    match capture) borrow binding of a non-value local, with its const
    verdict (`source.readonly`). Codegen's branch pre-decl reads the
    accumulated fact to pick the pointer (alias) form for borrow-only names
    -- materialized here so the form discriminator is defined by sema, not
    re-derived by a codegen body walk."""
    if var_type is None or binds_value_copy(var_type):
        return
    # Binding a second name to a record hands out a second write path to its
    # fields. Whether the alias is ever written through is a whole-body
    # question this bind cannot answer, so a str/bytes view borrowed out of
    # anything under the aliased storage falls back to an owned copy.
    if source.alias_key is not None:
        ctx.mark_all_view_borrowers_mutated(source.alias_key)
    record_borrow_binding(ctx, name, const=source.readonly, at=source.value,
                          source_path=source.path)


def record_borrow_binding(ctx: 'SemanticContext', name: str, *,
                          const: bool, at: 'TpyExpr | TpyStmt | None',
                          source_path: 'ElemPath' = ()) -> None:
    """Record a borrow binding of a non-value local whose const verdict the
    caller already knows.

    For bindings that have no statement-level init expression to inspect -- a
    `with` target borrows `__enter__()`'s result, which is a property of the
    method, not of an expression in the body.
    """
    prev = ctx.func.stmt_borrow_decls.get(name, False)
    ctx.func.stmt_borrow_decls[name] = prev or const
    note_nonowning_bind(ctx, name, at, source_path=source_path)


# A place read's steps from its root out: a field name or a constant tuple
# index (`ElemPath` addresses a tuple's leaves only).
ReadPath = tuple['int | str', ...]


@dataclass(frozen=True)
class BindingSource:
    """What a binding of a name reads -- element `path` of `value` (`()`:
    the value whole) -- with the verdicts that depend on the source alone,
    decided once where the source is built (`binding_source`,
    `BindingSource.element`), so the binder reads fields instead of telling
    sources apart. An element binding records what its element read
    `x = t[i]` would, except that a `handover` element -- one the value
    hands over (`unpack_target_records`) -- is the binding's own.

    `lvalue`: the source names existing storage. `owned`: the source
    creates the object the binding then owns (`binds_owned_value`; a
    handed-over element). `readonly`: what the binding reads is readonly
    (a call's result exactly when its declared return says so; an element
    of a readonly value, or a readonly element). `record_ctor`: a record
    constructor call. `name`: the value is a whole name. `non_null`: a
    `Ptr` value proven non-null. `temp_init`: the value names the temp of
    a parser-desugared literal unpack (`a, k = (x, y)` binds
    `a = __unpack_N_0`), initialized from this element. The defaults are a
    place's, which is all a loans-only reader (a tuple leaf's loans) looks
    at."""
    value: TpyExpr
    path: ElemPath = ()
    handover: bool = False
    lvalue: bool = True
    owned: bool = False
    readonly: bool = False
    record_ctor: bool = False
    name: 'TpyName | None' = None
    non_null: bool = False
    temp_init: 'TpyExpr | None' = None

    @property
    def reads(self) -> TpyExpr:
        """What the binding reads: the element a desugared unpack's temp
        holds, whatever coercion wraps the temp's name, else the value."""
        return self.temp_init if self.temp_init is not None else self.value

    @classmethod
    def element(cls, value: TpyExpr, path: ElemPath, *, handover: bool,
                lvalue: bool, readonly: bool) -> 'BindingSource':
        """The source of a binding of element `path` of `value`: a place
        unless the value hands it over or is no place itself (an element
        of a call's result that lends none of it)."""
        return cls(value, path, handover, lvalue=lvalue and not handover,
                   owned=handover, readonly=readonly)

    @property
    def alias_key(self) -> 'StorageKey | None':
        """The keyed place the binding becomes a second name of; an element
        of a value is a subscript hop, which keys no path."""
        return None if self.path else path_key(peel_coerce(self.value))


def binding_source(an: 'StatementAnalyzer | ExpressionAnalyzer',
                   value: TpyExpr, *,
                   unpack_target: bool = False) -> BindingSource:
    """The source of a binding of `value` whole, its verdicts decided here
    once (`BindingSource`); `unpack_target`: the binding is a desugared
    literal unpack's bind of its temp (`TpyVarDecl.unpack_target`)."""
    ctx = an.ctx
    lvalue = an.compat.is_lvalue(value)
    temp = peel_coerce(value)
    temp_decl = (ctx.func.var_decl_by_name.get(temp.name)
                 if unpack_target and isinstance(temp, TpyName) else None)
    return BindingSource(
        value,
        lvalue=lvalue,
        owned=not lvalue and binds_owned_value(ctx, value),
        readonly=reads_readonly(ctx, value),
        record_ctor=(isinstance(value, TpyCall)
                     and isinstance(value.func, TpyName)
                     and ctx.registry.get_record(value.func.name) is not None),
        name=value if isinstance(value, TpyName) else None,
        non_null=expr_yields_non_null_ptr(value, ctx.func.non_null_ptr_vars),
        temp_init=temp_decl.init if temp_decl is not None else None)


def literal_element_source(source: BindingSource) -> BindingSource:
    """`source` with the tuple-literal hops of its element path taken
    (through the coercions around each literal): an element of a literal
    is that element's own value, as written (a place's source, as a
    loans-only reader reads it)."""
    value, path = source.value, source.path
    while (path and isinstance(lit := peel_coerce(value), TpyTupleLiteral)
           and path[0] < len(lit.elements)):
        value, path = lit.elements[path[0]], path[1:]
    return source if path == source.path else BindingSource(value, path)


def reads_readonly(ctx: 'SemanticContext', value: TpyExpr) -> bool:
    """Whether `value` reads as readonly: the type sema gave it says so."""
    return isinstance(ctx.get_expr_type(peel_coerce(value)), ReadonlyType)


def paths_overlap(path: ElemPath, paths: Iterable[ElemPath]) -> bool:
    """Whether the leaf at `path` lies under one of `paths` or above it:
    a whole leaf `()` overlaps every path."""
    return any(path[:len(p)] == p or p[:len(path)] == path for p in paths)


def direct_elements(paths: Iterable[ElemPath]) -> frozenset[int]:
    """The top-level elements that are themselves one of the element
    `paths` -- a reference leaf at `(i,)`, not one nested under `i`."""
    return frozenset(p[0] for p in paths if len(p) == 1)


@dataclass(frozen=True, slots=True)
class NonOwningBind:
    """What a local's bindings to storage that already exists add up to,
    for the whole function (`FunctionTrackingState.nonowning_bind`): what
    they borrow -- None for the whole value, else the tuple element paths
    (`alias_rebind.ElemPath`) some binding borrows -- and the line of the
    first one borrowing the whole value or a top-level element
    (`direct_elems`). A local with no such binding is owning."""
    line: int | None
    elems: frozenset[ElemPath] | None
    # Each binding folded in, in order: what it borrows and its line.
    binds: tuple[tuple['frozenset[ElemPath] | None', 'int | None'], ...] = (
        field(default=(), compare=False))

    def line_at(self, path: ElemPath) -> int | None:
        """The line of the first binding borrowing at, above or under
        element `path`."""
        for elems, line in self.binds:
            if elems is None or paths_overlap(path, elems):
                return line
        return None

    def borrowed_paths(self,
                       paths: Iterable[ElemPath]) -> frozenset[ElemPath]:
        """The element `paths` this fact borrows: those at or under a path
        it names (every one for the whole value)."""
        if self.elems is None:
            return frozenset(paths)
        elems = self.elems
        return frozenset(p for p in paths
                         if any(p[:len(e)] == e for e in elems))

    def direct_elems(self, arity: int) -> frozenset[int]:
        """The top-level elements of a tuple of `arity` this fact borrows
        themselves (every one for the whole value); a path nested under an
        element is not the element."""
        return frozenset(p[0] for p in self.borrowed_paths(
            (i,) for i in range(arity)))

    def borrows_direct(self) -> bool:
        """Whether the fact borrows the whole value or a top-level element."""
        return self.elems is None or bool(direct_elements(self.elems))


def note_nonowning_bind(ctx: 'SemanticContext', name: str,
                        at: 'TpyExpr | TpyStmt | None',
                        elems: 'frozenset[ElemPath] | None' = None, *,
                        source_path: 'ElemPath | None' = None) -> None:
    """The one writer of the ownership fact: a binding of `name`, noted at
    node `at`, that makes it refer to storage that already exists, wholly
    (`elems` None) or at those tuple element paths. Every such binding is
    kept (`nonowning_sites`): an iteration site reads the ones inside its
    own body. A function LOCAL's entry folds them as they come, for the
    whole function (`FunctionTrackingState.nonowning_bind`); a module's
    names and a parameter are no LOCAL (a parameter's ownership is its
    declared type, never a binding's). `source_path`: the element of the
    source value at `at` the binding refers to (an unpack target's)."""
    func = ctx.func.current_function
    entry = ctx.func.nonowning_sites.setdefault(name, NonOwningNotes())
    entry.notes.append(NonOwningNote(at, elems, source_path or ()))
    if (ctx.in_function_body()
            and not any(p == name for p, _ in func.params)):
        entry.local = fold_nonowning(entry.local, at, elems)


class NonOwningNote(NamedTuple):
    """One binding of a name to storage that already exists: its node
    (`at`, the source value's), the element paths of the name it borrows
    (None: the whole value) and the element of the source value it refers
    to (`source`; `()`, the whole value)."""
    at: object
    elems: 'frozenset[ElemPath] | None'
    source: ElemPath


@dataclass(slots=True)
class NonOwningNotes:
    """The bindings of one name to storage that already exists
    (`note_nonowning_bind`), and what the LOCAL ones add up to (`local`;
    None for no LOCAL binding)."""
    notes: list[NonOwningNote] = field(default_factory=list)
    local: NonOwningBind | None = None


def fold_nonowning(rec: NonOwningBind | None, at: object,
                    elems: 'frozenset[ElemPath] | None') -> NonOwningBind:
    """`rec` with one more LOCAL binding at `at`: the union of what they
    borrow, and the line of the first one borrowing the whole value or a
    top-level element (a binding borrowing only nested paths yields it to a
    later one)."""
    loc = getattr(at, "loc", None)
    line = loc.line if loc is not None else None
    binds = (rec.binds if rec is not None else ()) + ((elems, line),)
    if rec is not None:
        if not NonOwningBind(line, elems).borrows_direct() or (
                rec.borrows_direct() and rec.line is not None):
            line = rec.line
        elems = (None if rec.elems is None or elems is None
                 else rec.elems | elems)
    return NonOwningBind(line, elems, binds)


@dataclass(eq=False)
class OwningRead:
    """A read of local `name` whose verdict waits for something the walk
    has not reached yet: a move an owning sink made out of the local on the
    ownership fact as it stood at the read (`settle_owning_reads` turns it
    into a copy if a later binding makes the local non-owning), or a copy
    warning a loop holds until its mode is known. `node` is the read (the
    subscript for an element, the loop for a consuming `for`). Each kind of
    read is its own subclass, carrying what its settlement needs."""
    name: str
    node: Any


@dataclass(frozen=True)
class SinkCopy:
    """The copy an owning sink other than an `Own` slot makes of a source
    it does not own, in that sink's own words (`own_copy.slot_message`):
    `display` copied into `dest` (a field, a container, `Any`, a tuple
    element of one) of payload `target`, or each element (`kind`
    `KIND_ELEMENTS`, remedy `hint`)."""
    display: 'TpyType'
    target: 'TpyType'
    dest: str
    kind: str = own_copy.KIND_SLOT
    hint: str = ""


@dataclass(eq=False)
class OwnIterMove(OwningRead):
    """`own_iter(name)`, the `call`."""
    call: Any


@dataclass(eq=False)
class ConsumingLoop(OwningRead):
    """A `for` over the local that consumes its elements; `revert` turns it
    back into borrowing iteration."""
    revert: Callable[[], None]


@dataclass(eq=False)
class FinallyCapture(OwningRead):
    """The finally-deferred capture of a returned local (`ret`, at tuple
    member `path`; None for the whole value): the return moves it out after
    the finally chain."""
    ret: Any
    path: 'tuple[int, ...] | None'
    # The deferral itself put the read's last-use mark back (the finally's
    # reads withheld it): an eager capture takes it away again.
    restored_last_use: bool = False
    # The top-level tuple elements the result owns (None: the whole value):
    # the capture moves those out of the local, and lends the rest.
    owned_elements: 'frozenset[int] | None' = None


@dataclass(eq=False)
class UnpackClaim(OwningRead):
    """The walk's claim on the tuple NAME an unpack (`stmt`) consumes:
    which targets own the element they bind (`stmt.is_owned`), taken
    before the body settles. Settlement holds it to the source's record."""
    stmt: Any


@dataclass(eq=False)
class OpenResultCopy(OwningRead):
    """A last-use read of an open-result local at a slot that owns only
    where `T` is `Own[X]`: it hands its value on iff the settled fact says
    the local owns there (`BodyOwnership.open_owning`); otherwise the read
    copies at an `Own` instantiation and `obligation` is recorded."""
    obligation: Any


@dataclass(eq=False)
class UnneededCopy(OwningRead):
    """`copy(name)` (the `call`) at an owning sink where the bare name
    would move: the advice to drop the copy holds only for an owning
    local."""
    call: Any


@dataclass(eq=False)
class CopyWords(OwningRead):
    """The words of one owning sink's copy diagnostic, registered by the
    walk and printed at settlement where the place that took `source` (or
    the literal `source` is a member of) copies a part at or under `path`
    (`takings.copies_at`). The walk decides no copy. `text` builds the
    message from the note on the read's binding (`note`, called at
    settlement; None: no note); an ERROR is the copy a non-copyable payload
    cannot make. `hedge` holds an open payload's obligation fields
    (`own_copy.OwnCopyObligation`), `part` the type of the part at `path`,
    which the words of several places keeping it name."""
    source: Any
    path: tuple[int, ...]
    level: DiagnosticLevel
    text: Callable[[str], str]
    loc: SourceLocation | None
    note: Callable[[], str] | None = None
    hedge: tuple | None = None
    part: TpyType | None = None


class HeldDefault(NamedTuple):
    """What a default's commit at one slot publishes: its landings and its
    takings."""
    landings: IdentityMap
    takings: IdentityMap


class _ClassConstantSentinel:
    """Sentinel for a class-constant initializer's context (not a function,
    but not None either).

    Truthy so that `if ctx.func.current_function:` passes, but fails
    `isinstance(ctx.func.current_function, TpyFunction)` checks.
    """
    __slots__ = ()
    def __bool__(self) -> bool:
        return True
    def __repr__(self) -> str:
        return "<CLASS_CONSTANT>"


CLASS_CONSTANT_CONTEXT = _ClassConstantSentinel()


def is_body_like_scope(current_function: 'TpyFunction | _ClassConstantSentinel | None') -> bool:
    """True when the current context supports pending-type resolution.

    Function bodies -- the module's `__tpy_init` carrier among them -- have
    a ``FunctionTrackingState`` with ``pending_resolutions`` plumbed through
    and ``deduction.resolve_all()`` runs at the end of each. Registration-
    time contexts and no-context states do not, so empty literals and
    similar late-typed constructs must reject there.
    """
    return (isinstance(current_function, TpyFunction)
            or current_function is CLASS_CONSTANT_CONTEXT)


@dataclass
class RecordContext:
    """State for the record currently being analyzed (type params, bounds)."""
    record: TpyRecord | None = None
    type_params: list[str] | None = None
    type_param_bounds: dict[str, TpyType] | None = None


class SitedKey:
    """A storage key with the binding site its root name resolved to where
    the key was read (None: a parameter, a local or the receiver): what a
    loop binding iterates, what a borrow-form tuple local points into. The
    site is taken there, never re-resolved from the name later, since a
    later binding may shadow that name (`[n.bump() for n in n.kids]`, a
    comprehension target named like an alias's source). Equal by the site's
    identity: two bindings of one name are two storages."""
    __slots__ = ('key', 'site', 'holds', 'via_handle')

    def __init__(self, key: StorageKey, site: object = None,
                 holds: bool | None = None, via_handle: bool = False) -> None:
        self.key = key
        self.site = site
        # What the entrance that handed the key out says of it, not part of
        # its identity: whether a write through a member key writes its
        # root (`LoanInfo.holds_root`; None: undecided there), and whether
        # it was reached only across a handle.
        self.holds = holds
        self.via_handle = via_handle

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, SitedKey) and self.key == other.key
                and self.site is other.site)

    def __hash__(self) -> int:
        return hash((self.key, id(self.site)))

    def __repr__(self) -> str:
        return f"SitedKey({self.key}, {type(self.site).__name__})"


@dataclass(frozen=True, slots=True)
class BindingProvenance:
    """Per-local escape/ownership provenance: one record per local.

    Two merge lattices apply at flow joins (see
    flow_facts.merge_binding_provenance):

      * MUST facts (INTERSECT -- survive only if they hold on every path):
        `safe_to_return` and `param_derived`. Invariant: `param_derived`
        implies `safe_to_return` (safe is the documented superset, so an
        intersecting join that reaches via different safe sources keeps the
        local safe). Consulted by is_dangling_return / is_param_derived_expr.

      * HAZARD facts (UNION -- flagged if they hold on any path), all for
        tuple-typed locals: `owns_fresh_idxs` (the elements that own fresh
        non-value storage -- borrowing any across a yield/return dangles), `owning_storage` (bound from an owning-tuple call -- a
        borrow-form return would address into the dying local),
        `copy_into_own_idxs` (elements held by reference -- a plain borrow,
        or an owned source not moved in -- which COPY at a NAME->Own[T] slot
        and warn, the copy-into-owned analog).

    Absent name == default record by construction: callers prune all-default
    records, so a name's membership and its facts stay equivalent under both
    lattices (an absent name contributes the default to every field).
    """

    safe_to_return: bool = False
    param_derived: bool = False
    owns_fresh_idxs: frozenset[int] = frozenset()
    owning_storage: bool = False
    copy_into_own_idxs: frozenset[int] = frozenset()
    # HAZARD (UNION): storage roots a borrow-form tuple local's element
    # pointers alias (terminal roots, pre-expanded at record time). The
    # mark functions trace a yield/return of the bare name through it.
    borrow_source_roots: frozenset[SitedKey] = frozenset()


_DEFAULT_PROVENANCE = BindingProvenance()


class NestedMutationMark(NamedTuple):
    """One mutation mark made inside a nested def, kept for the replay into
    the enclosing function. `receiver` is `self_site_is_receiver`'s answer
    for a mark on `self`, taken where the mark was made. With a `callee`
    the write happens only if that callee writes through its slot `slot`
    (-1: its receiver): it replays as a call edge on the enclosing
    function, element-stepped with `via_element`, and `lent` when the
    argument is a handle over the name (`MutationCallEdge.lent`), carrying
    the call's record of what it writes through each slot (`writes`,
    `CallArgWrites`)."""
    key: StorageKey
    through_field: bool
    structural: bool
    via_element: bool
    receiver: bool
    callee: 'FunctionInfo | None' = None
    slot: int = -1
    lent: bool = False
    protocol_only: bool = False
    writes: 'CallArgWrites | None' = None
    # The call's argument is the captured name itself, so it forwards the
    # enclosing function's protocol parameter where that name is one
    # (`MutationCallEdge.forward_slots`).
    whole: bool = False
    # The callable value whose call made a mark with no `callee`: its body
    # is unknown, so the mark stands for the write it may make.
    via: str | None = None


class ClosureWrites(NamedTuple):
    """What a closure's body writes (`SemanticContext.nested_def_writes`):
    the closure's node, the mutation marks its body made, and -- for a
    nested def -- the call edges that hand one of its own parameters to a
    callee (`MutationCallEdge.param_map` indexes its parameters), which
    write it once the callee's facts are final."""
    closure: object
    marks: tuple[NestedMutationMark, ...]
    param_edges: tuple[MutationCallEdge, ...] = ()


@dataclass(eq=False)
class LambdaWrites:
    """The write record of a lambda whose body is being analyzed: the
    marks its body makes (`NestedMutationMark`), each on one of its
    `captures` -- a name it reads from the enclosing scope, with the
    binding site that name resolves to there (`binding_site`). A lambda
    runs in the enclosing function state, so the mark producers file into
    every lambda around them whose capture the written storage is; a name
    a lambda inside binds itself (its parameter) resolves to another site
    and is no capture of the one around it."""
    captures: dict[str, object]
    marks: list[NestedMutationMark] = field(default_factory=list)

    def captures_node(self, name: str, site: object) -> bool:
        return name in self.captures and self.captures[name] is site


class LoopSources(NamedTuple):
    """What one loop binding iterates, keyed by its binding site.

    `loans`: the storage the iteration's loans are filed under. `reach`:
    what a write through the binding reaches -- the loans, or, where no
    loan is proven (an assumed or multi-hop lend), the roots the iterable
    holds. `elems`: per tuple element, when the iterator's yield names
    each element's own source (`zip(xs, ys)`)."""
    loans: tuple[SitedKey, ...]
    reach: tuple[SitedKey, ...]
    elems: tuple[tuple[SitedKey, ...], ...] | None = None


def is_loop_site(site: object) -> bool:
    """Whether a binding site binds a loop or comprehension variable or a
    lambda parameter, the bindings whose constness `resolve_loop_bindings`
    decides."""
    return isinstance(site, (TpyForEach, TpyComprehensionGenerator,
                             LambdaParamSite))


def _slot_sources(site: object, name: str, srcs: LoopSources,
                  fallback: bool) -> tuple[SitedKey, ...]:
    """What a write through `name`, one of `site`'s targets, reaches: its
    own tuple element's source where the yield names one; else the loans,
    or with `fallback` what the binding reaches without one."""
    if (srcs.elems is not None and isinstance(site, TpyComprehensionGenerator)
            and site.unpack_vars is not None and name in site.unpack_vars):
        i = site.unpack_vars.index(name)
        if i < len(srcs.elems):
            return srcs.elems[i]
    return srcs.reach if fallback else srcs.loans


# A closure capture a write reaches: `(name, element step, lent, lambda)`,
# the lambda whose capture it is (`LambdaWrites`), None for the nested def
# being analyzed.
CapturedWrite = tuple[str, bool, bool, 'LambdaWrites | None']


class WriteReach(NamedTuple):
    """What a callee's write through one operand reaches
    (`SemanticContext.write_reach`): the loop bindings, the caller params
    (-1: the receiver) each as `(index, element step, lent)`, the captures
    of the closures around it (`CapturedWrite`) -- in a nested def the
    enclosing function's names, in a lambda the names it reads from around
    it -- and whether the bindings are reached only across a handle."""
    bindings: tuple[object, ...] = ()
    params: tuple[tuple[int, bool, bool], ...] = ()
    captured: tuple[CapturedWrite, ...] = ()
    bindings_lent: bool = False


class ReceiverCredit(NamedTuple):
    """What a mutating call on a receiver operand writes
    (`SemanticContext.receiver_credits`): the name, and what its mutation
    is deferred to Phase 2 under -- the caller params it reaches
    (`WriteReach.params`), the loop bindings it climbs through, and the
    closure captures (`write_reach`). Deferred when any is non-empty;
    marked at once otherwise."""
    name: str
    targets: tuple[tuple[int, bool, bool], ...] = ()
    bindings: tuple[object, ...] = ()
    captured: tuple[CapturedWrite, ...] = ()

    @property
    def deferred(self) -> bool:
        return bool(self.targets or self.bindings or self.captured)


class LambdaResultCheck(NamedTuple):
    """A lambda whose result is a borrow: refused once every body is
    analyzed if the borrow roots in a temporary its body creates
    (`SemanticContext.pending_lambda_borrow_checks`). `slot`: the callable
    slot whose contract typed the result, None for a result inferred from
    the body; `factory_of`: the class a synthesized factory lambda stands
    for; `member`: the class member the slot is (`SlotHint.member`)."""
    lam: 'TpyLambda'
    slot: 'CallableType | None'
    factory_of: str | None
    member: 'ClassMember | None' = None


class ClimbNode(NamedTuple):
    """One storage a write climbs through (`storage_climb`). `site` is the
    binding site the root name resolves to (None: a parameter, a local or
    the receiver); `via_element` says the climb reached it through an
    element or a borrow, not as the name written; `loop_elem` that it
    crossed a loop or comprehension binding to what that iterates (an
    element step); `handle` that it crossed a handle loan (`SitedKey.
    via_handle`), so only what a callee writes through the handle's
    referent reaches it."""
    key: StorageKey
    site: object
    through_field: bool
    via_element: bool
    loop_elem: bool = False
    handle: bool = False


class OwnSlot(NamedTuple):
    """What a consume credits for the never-consumed warning: Own param
    `param` as a whole, or owned element `index` of tuple param `param`."""
    param: str
    index: int | None = None


class ConsumeCause(Enum):
    """Why sema consumed a name: what a later read's diagnostic names."""
    CONSUMING_METHOD = auto()
    AWAIT = auto()
    CORO_BIND = auto()
    # The first read of an owning iterable (`traversed_once`): a
    # traversal, a hand-over to an iterating slot, or an alias binding.
    TRAVERSAL = auto()


class ParkedFunctionState(NamedTuple):
    """A body's function state kept for a check that runs after the body
    (`SemanticContext.reenter`): a generator's yield rooting checks, a
    pointer-tuple rebind's declared-slot check.

    `scope` and `ns` are parked beside the state because the body-exit path
    nulls them ON that state, and a site inside a block has a scope of its
    own: the rooting check asks whether a yield source is rooted in durable
    storage, and with no scope a local that shadows a module global reads as
    the global and is wrongly certified as durable.
    """

    func: Any
    state: 'FunctionTrackingState'
    scope: Scope | None
    ns: Namespace | None


class GenexprCreation(NamedTuple):
    """A generator expression's function, the function whose body creates
    it directly (a nested def or an enclosing generator expression
    included), and the captures that read that creator's own binding --
    not one a comprehension or lambda around the expression makes."""

    func: TpyFunction
    creator: TpyFunction
    reads_creator: tuple[str, ...]


class ParkedRebind(NamedTuple):
    """A rebind's declared-slot check parked until its body's final
    pointer-tuple set exists (`TypeCompatibility.park_repointed_tuple_check`).

    `flow` is the site's flow state, which the re-run applies: the body's
    end state holds the loan this very rebind registered after its site
    check, and ownership, consumes and narrowing of a later point, any of
    which would answer the value's move question as the site did not."""

    parked: ParkedFunctionState
    name: str
    stmt: TpyVarDecl
    value_expr: TpyExpr
    value_type: TpyType
    var_type: TpyType
    context: str
    flow: FlowFacts


@dataclass(frozen=True, slots=True)
class PendingLocal:
    """A loop body's or `for` head's binding, promoted into scope by the
    first read (or binding) after the loop.

    `first_stack` is the enclosing-statement stack at the FIRST binding: the
    promotion anchors the C++ pre-declaration against it, and the read's own
    stack says how far out the declaration has to go to reach both sites.
    `head_stmt` is the `for` statement while the entry is that head's loop
    variable, None once a loop body owns it. `head_first` says the first
    binding was a `for` head -- its variable or a tuple-unpack head's
    target. A later head over a body-first local's name binds it when the
    name is live after that head's loop, a head-first one only once a read or
    binding placed its declaration; either is bound once so declared. A
    promoted body-first entry stays in the table, so its origin outlives
    the promotion. `credit_under`: where the name's loop credit
    (`loop_bound_assigned`) counts at a promoting read -- anywhere (`()`),
    only at a read nested in these statements (the entry replaced an
    earlier head's, whose loop-scoped variable earned the credit on the
    paths that skip this binding), or nowhere (None)
    (BUGS.md#head-first-loop-var-then-head-uninitialized).
    """

    var_type: TpyType
    first_stack: tuple[TpyStmt, ...]
    head_stmt: TpyStmt | None
    head_first: bool
    credit_under: tuple[TpyStmt, ...] | None = ()

    @property
    def is_body_first(self) -> bool:
        return self.head_stmt is None and not self.head_first

    @staticmethod
    def credit_prefix(loop_stack: tuple[TpyStmt, ...],
                      earned: bool) -> tuple[TpyStmt, ...] | None:
        """The `credit_under` of a binding that replaces an earlier head's
        entry, at the loop whose stack (the loop itself last) is
        `loop_stack`: the credit holds only after this loop, nested in what
        encloses it, and only if this loop earned it."""
        return loop_stack[:-1] if earned else None

    def credit_counts_at(self, stack: Sequence[TpyStmt]) -> bool:
        """Whether the loop credit counts at a read whose enclosing-statement
        stack is `stack`."""
        under = self.credit_under
        return (under is not None and len(stack) >= len(under)
                and all(a is b for a, b in zip(under, stack)))


def binding_loop_line(pending: 'PendingLocal') -> int | None:
    """The header line of the loop that binds pending local `pending`:
    its `for` head, else the innermost loop around its first binding."""
    loop = pending.head_stmt
    if loop is None:
        loop = next((s for s in reversed(pending.first_stack)
                     if isinstance(s, (TpyForEach, TpyWhile))), None)
    loc = getattr(loop, "loc", None)
    return loc.line if loc is not None else None


@dataclass(frozen=True, slots=True)
class CompTarget:
    """A target a comprehension clause binds: clause `clause` of `comp`,
    whose clauses all bind into its scope at `depth` (a depth, not the
    `Scope`: a state snapshot copies the list, and must not clone a live
    scope)."""

    name: str
    comp: TpyExpr
    clause: int
    depth: int


@dataclass(eq=False)
class CompCandidate:
    """A comprehension clause whose source may be given up to its consuming
    `__iter__`, decided once its element(s) are analyzed, as a `for` loop's
    consumption is after its body: the reads of its variable that move it
    out if it does (`moves`), each with the move it makes then
    (`CompMove`), and the clause's own bookkeeping that waits for the
    verdict (`finish`). `step` is the type of a step of the clause's
    source."""

    step: Any
    moves: list[tuple[Any, Any]] = field(default_factory=list)
    finish: Any = None


def type_param_kind(found: object) -> 'TypeParamKind | None':
    """The kind of the type parameter lookup result `found` binds, None
    when it binds no type parameter."""
    if (isinstance(found, NameBinding)
            and found.kind is BindingKind.TYPE_PARAM):
        assert isinstance(found.type, TypeParamRef)
        return found.type.kind
    return None


def type_param_here(name: str, owner: str | None, why: str) -> str:
    """The refusal text of type parameter `name` (of `owner`, when given)
    read where it cannot be, `why` saying what the position needs."""
    of = f" of '{owner}'" if owner else ""
    return f"'{name}' is a type parameter{of} here{why}"


@dataclass
class LoopClauseEdges:
    """Every edge that leaves one loop's BODY clause, and their verdict.

    A `break` leaves past the `else` and out of the loop, a `continue`
    jumps back to the head and still reaches the `else`, and the body's
    own end falls through to the head as well -- so a name first bound in
    the clause counts as assigned after the loop only when it is bound on
    all of them. `body_assigned` is what the continue and fall-through
    edges join to, taken while the body's state is still live;
    `_finish_loop_clauses` is the one consumer of the whole record.
    """

    breaks: list[frozenset[str]] = field(default_factory=list)
    continues: list[frozenset[str]] = field(default_factory=list)
    body_assigned: frozenset[str] = frozenset()
    # The names traversed by each `break`, in `breaks`' order.
    break_consumed: list[frozenset[str]] = field(default_factory=list)


class Operand(NamedTuple):
    """One operand of a comparison or membership test."""
    # As analyzed (narrowed, a number literal's its own), then as settled.
    type: TpyType
    # Whether it is a readonly receiver, which only the scope open at the
    # node says.
    readonly: bool = False
    # A container literal's own type, only its elements settled: what it is
    # as an argument, where the parameter gives it its type, as it does a
    # number literal's. None for any other operand.
    literal: TpyType | None = None

    @property
    def argument(self) -> TpyType:
        """The type it is ranked with as an argument."""
        return self.type if self.literal is None else self.literal


class PendingOperation(NamedTuple):
    """A comparison or membership test of a body still under analysis."""
    node: TpyBinOp
    left: Operand
    right: Operand


class PendingLoop(NamedTuple):
    """A `for` or a comprehension clause of a body still under analysis,
    over `source`."""
    node: TpyForEach | TpyComprehensionGenerator
    source: Operand


def loop_key(node: TpyForEach | TpyComprehensionGenerator
             ) -> TpyForEach | TpyComprehensionGenerator:
    """What the record of loop `node` is kept under: a loop built for a
    generator expression is its clause."""
    return getattr(node, "comp_clause", None) or node


@dataclass
class FunctionTrackingState:
    """Per-function analysis state.

    Extracted from SemanticContext to keep that class from growing unbounded.
    Reset between functions and saved/restored for nested-def isolation.
    Accessed explicitly by callers via ``ctx.func.<field>``.
    """

    # --- Analysis state (per-function) ---
    current_scope: Scope | None = None
    current_function: TpyFunction | _ClassConstantSentinel | None = None
    # The function or method whose emitted body the code under analysis lands
    # in: itself, or the one a nested def or a genexpr is written in.
    body_root: TpyFunction | None = None
    # Whether a parameter is a static-protocol template one
    # (`protocol_param_alternatives`), the only reader of the per-statement
    # post-narrowing facts; None until asked.
    has_protocol_template_param: bool | None = None
    current_ns: Namespace | None = None
    loop_depth: int = 0
    # One entry per loop whose body is open, innermost last; `break` and
    # `continue` file their snapshots on the innermost. Per-loop, not
    # per-function: a nested def analyzed inside a loop body gets a fresh
    # state (and `loop_depth == 0` with it), so its own `break` cannot
    # reach this loop's record.
    loop_clause_edges: list[LoopClauseEdges] = field(default_factory=list)
    # Enclosing compound statements (if/while/for/with/try/match), outermost
    # first, while their bodies are analyzed. A loop-body-first local is
    # function-scoped in Python, so the binding's stack and the read's are
    # what place its single C++ declaration (see `_pending_decl_anchor`):
    # anchored on the loop itself it lands inside an enclosing block's scope,
    # or before an unrelated sibling loop that then redeclares the name.
    compound_stack: list[TpyStmt] = field(default_factory=list)

    # --- try/except control flow (per-function: a nested def must not
    #     inherit the enclosing function's handler context, or its
    #     @error_return calls pass the must-handle check and emit gotos
    #     to labels outside the lambda) ---
    try_except_error_type: str | None = None
    # Set by the call check when a call's @error_return failure is admitted
    # BECAUSE `try_except_error_type` matches it; the enclosing
    # `_analyze_try_body` reads it back into `TpyTry.handled_error_return`.
    try_except_error_handled: bool = False
    in_except_tier: TryTier | None = None
    # Whether the current except handler has an 'as e' binding (needed for return-tier re-raise)
    in_except_has_binding: bool = False
    # True when analyzing a finally body
    in_finally: bool = False
    # True while a `return` statement's value is analysed: a consuming
    # method's field read there is already in a return, so "move it in a
    # `return`" is no remedy for it.
    in_return_value: bool = False
    # Stack (one frame per finally body being analyzed) of local names a
    # finally-deferred return in the corresponding try borrowed: `del` of
    # such a name inside the finally would free storage the pending return
    # still reads (CPython keeps the object alive via the stashed reference).
    # One map per enclosing finally being analysed: a name a pending
    # deferred return borrows -> (the return as a diagnostic quotes it, the
    # (return, tuple member path or None) sites that defer it).
    pending_return_borrows: list[dict[str, tuple[str, list[tuple['TpyReturn', 'tuple[int, ...] | None']]]]] = field(default_factory=list)

    # --- Container literal tracking (lists, dicts and sets alike) ---
    variable_to_literal: dict[str, int] = field(default_factory=dict)
    pending_resolutions: list[int] = field(default_factory=list)
    # Keyed by the TpyMethodCall; survives `save_function_state`'s deep
    # copy with its keys intact (see `IdentityMap.__deepcopy__`).
    pre_analyzed_method_args: IdentityMap = field(default_factory=IdentityMap)
    # Comprehension/genexpr nodes cache their element/key/value type in a
    # snapshot field (result_elem_type etc.) taken during analysis. When that
    # snapshot is a Pending* container type (a list-literal element), the
    # deferred resolver only updates the element node's type, leaving the
    # snapshot stale -- it must be finalized from the registry after
    # resolve_all. Recorded as (node, attr_name) pairs.
    pending_elem_type_fields: list[tuple[object, str]] = field(default_factory=list)
    # Expression nodes whose cached `expr_types` entry holds a Pending* leaf
    # nested in a composite (`list[Pending]` from a non-array comprehension,
    # `tuple[Pending,...]`). Recorded at set_expr_type so the finalization pass
    # rewrites only these nodes -- never a sweep over the module-wide cache.
    pending_composite_exprs: list[object] = field(default_factory=list)
    # Expression nodes typed as a container literal -- a list, a dict, a
    # set -- with a part still a pending number, or not known yet, when
    # they were analyzed; resolve_all gives each the type its record
    # resolved to.
    pending_container_exprs: list[object] = field(default_factory=list)
    # (`PlacementTable.arm_decls` key, name, the arm statement declaring
    # it), inner links first (analysis order): resolve_all gives each
    # declaring binding the joined type once it settles.
    arm_decl_sites: list[tuple[TpyStmt, str, TpyStmt]] = field(
        default_factory=list)

    # --- Pending generic instance tracking ---
    pending_generic_instances: dict[int, PendingGenericInstanceInfo] = field(default_factory=dict)
    variable_to_generic_instance: dict[str, int] = field(default_factory=dict)
    # Locals whose generic type arguments a later method call inferred:
    # the resolved type and the line of the binding. A type argument the
    # user never wrote is no slot a wider value narrows into.
    inferred_generic_locals: dict[str, tuple[TpyType, int]] = field(
        default_factory=dict)

    # --- String local tracking ---
    variable_to_str_var: dict[str, int] = field(default_factory=dict)
    str_source_borrows: dict[StorageKey, set[int]] = field(default_factory=dict)
    pending_str_resolutions: list[int] = field(default_factory=list)

    # --- Bytes local tracking ---
    variable_to_bytes_var: dict[str, int] = field(default_factory=dict)
    bytes_source_borrows: dict[StorageKey, set[int]] = field(default_factory=dict)
    pending_bytes_resolutions: list[int] = field(default_factory=list)

    # --- Pinned-view alias tracking (StrView/BytesView annotations) ---
    # source_name -> set of pinned-view borrower names. Pending views fall
    # back to the owned type via source_mutated; pinned views can't, so we
    # warn at source reassignment that the view dangles.
    pinned_view_aliases: dict[str, set[str]] = field(default_factory=dict)

    # --- Control flow ---
    # Every parent-initializer call in this __init__ (`super().__init__()` and
    # `Base.__init__(self, ...)`), with the spelling its diagnostic names.
    base_init_calls: list[tuple[TpyMethodCall, str]] = field(default_factory=list)
    super_del_call: TpyMethodCall | None = None
    pending_loop_vars: dict[str, PendingLocal] = field(default_factory=dict)
    loop_vars: set[str] = field(default_factory=set)
    # The targets of the comprehension clauses being analyzed, innermost
    # last: the loop vars a comprehension's write may lend through, and the
    # clause a read of one belongs to (`SemanticContext.comp_binding`).
    comp_targets: list[CompTarget] = field(default_factory=list)
    consumed_loop_vars: set[str] = field(default_factory=set)

    # --- Scope escape tracking ---
    var_scope_depth: dict[str, int] = field(default_factory=dict)
    # The scope-escape hoists (`PlacementTable.entry_backed_names`) and a
    # `try`'s predeclarations but a RETURN-tier one: slots no use moves
    # out of.
    hoisted_vars: set[str] = field(default_factory=set)
    # (alias, source) pairs the scope-escape check warned about: the
    # alias-rebind pass owes those no second warning at the source's rebind.
    escape_warned_aliases: set[tuple[str, str]] = field(default_factory=set)
    rvalue_vars: set[str] = field(default_factory=set)
    owned_locals: set[str] = field(default_factory=set)
    # Accumulator: all locals that were ever owned. Survives FlowFacts
    # save/restore (not in FlowFacts). The LOCAL entries of the ownership
    # fact (`binding_ownership`) are drawn from it at settlement.
    ever_owned_locals: set[str] = field(default_factory=set)
    # The generator-object locals sema made an object of their own: each
    # owns its frame, which no use moves (`note_owned_local`).
    owned_generator_locals: set[str] = field(default_factory=set)
    # Statement-level borrow bindings (var-decl / assign / walrus):
    # name -> any binding had a readonly/const source. A name bound ONLY
    # this way (never a fresh rvalue, no non-statement binding) takes the
    # pointer (alias) form at branch pre-decls. Accumulator like
    # ever_owned_locals -- survives FlowFacts restores.
    stmt_borrow_decls: dict[str, bool] = field(default_factory=dict)
    # Names bound by non-statement binding kinds (with-as, for-loop var,
    # match capture): their binding machinery owns the storage form, so
    # they are never pointer-form-eligible at branch pre-decls.
    nonstmt_bound_names: set[str] = field(default_factory=set)
    # Names bound by a construct rather than a statement that are nonetheless
    # borrow bindings: an explicit exception to nonstmt_bound_names so the borrow
    # snapshot keeps them pointer-form-eligible regardless of prescan/full-pass
    # ordering. Two members -- a match capture aliasing an lvalue subject, and a
    # `with` target (which borrows `__enter__()`'s result).
    nonstmt_borrow_bindings: set[str] = field(default_factory=set)
    # The bindings behind the ownership fact (`note_nonowning_bind`), an
    # accumulator like ever_owned_locals, by name: a LOCAL's fact folds them (`nonowning_bind`), an iteration
    # site reads the ones inside its own body.
    nonowning_sites: dict[str, 'NonOwningNotes'] = field(
        default_factory=dict)
    # The reads whose verdict is not settled yet (`OwningRead`): the
    # owning-sink moves out of locals, settled once the body's fact is
    # complete (`TypeCompatibility.settle_owning_reads`), and the loop
    # variables' copy warnings, settled when their loop's mode is decided.
    # The name reads holding a readonly leaf (`SemanticContext.read_keeps`),
    # which settle to the leaves their binding owns once the ownership fact
    # is complete (`TypeCompatibility.settle_read_keeps`).
    kept_reads: list = field(default_factory=list)
    owning_reads: list[OwningRead] = field(default_factory=list)
    # The place reads the body's owning sinks noted (`note_place_read`), in
    # walk order: settlement stamps which of them move (`moved_places`).
    noted_places: list[TpyExpr] = field(default_factory=list)
    # Where the body's diagnostics start, while its walk registers its
    # owning-sink copy diagnostics for settlement
    # (`SemanticContext.register_copy`): a function's body and the module's
    # top level, until they settle. None: emitted where they are found.
    copies_from: int | None = None
    # The body's ownership verdicts are settled: a sink checked after that
    # (a repointed tuple's declared-slot check) reads them as it registers.
    settled: bool = False
    # A consuming method's teardown proof over the settled body
    # (`TypeCompatibility._teardown_proof`); None until first asked.
    teardown_proof: bool | None = None
    # Every owning sink's registration of its source and slot
    # (`source_records.SinkRead`), one per canonical source node: their
    # per-leaf records are built from the settled verdicts once
    # `settle_owning_reads` ran.
    tuple_sinks: IdentityMap = field(default_factory=IdentityMap)
    # The union member each committing check landed a value in, by the
    # boundary that receives it (`landings`); published into
    # `SemanticContext.union_landings` when the body settles.
    union_landings: IdentityMap = field(default_factory=IdentityMap)
    # Each place of the body that takes ownership, by the boundary that
    # receives its value (`takings`); answered and moved into
    # `SemanticContext.module_takings` when the body settles.
    body_takings: IdentityMap = field(default_factory=IdentityMap)
    # Each literal's settled type, by the boundary it enters (`settled`);
    # moved into `SemanticContext.module_settled` when the body settles.
    body_settled: IdentityMap = field(default_factory=IdentityMap)
    move_through_vars: set[str] = field(default_factory=set)

    # --- Prescan / last-use ---
    current_reassigned_vars: set[str] = field(default_factory=set)
    # Every name the body binds anywhere, narrower-scoped bindings included,
    # plus every parameter it rebinds: whatever the function may destroy
    # after a return value is built, whichever block bound it.
    body_bound_names: frozenset[str] = frozenset()
    # CPython's local set of the body (`prescan.local_names_of`), each name
    # with its first binding's location: no read of one of these names may
    # resolve past the function's root scope.
    local_names: dict[str, 'SourceLocation | None'] = field(
        default_factory=dict)
    # Names a nested def rebinds via `nonlocal`: the reassigned-var scan does
    # not look into nested defs, and the closure may run at any point, so a
    # view borrowing such a name's storage is treated as reseated.
    nested_nonlocal_rebinds: set[str] = field(default_factory=set)
    # The enclosing function's `nested_nonlocal_rebinds`, seeded into a nested
    # def: a sibling closure it calls can rebind a name it captured.
    enclosing_nonlocal_rebinds: set[str] = field(default_factory=set)
    # Names a `del` in this body unbinds: the value is destroyed there, so
    # like a rebind it ends the storage a view or `const&` of it reads.
    deleted_names: set[str] = field(default_factory=set)
    # The objects this body may write in place anywhere, and the storage
    # each name may hold, through any binding (`prescan.InPlaceWrites`): for
    # a `String` / `bytearray`, writes that reseat the buffer a view of it
    # reads; for every flow fact, which spellings a write invalidates.
    in_place_writes: InPlaceWrites = field(default_factory=InPlaceWrites)
    # The compound-statement depth of the C++ block each local is declared
    # in (0: the function body, and every parameter), moved out when a
    # hoist declares it in front of an enclosing statement; written with
    # `var_scope_depth` by `declare_local`. A capture or global is absent.
    # Unlike `var_scope_depth` it counts every block (an `if` arm, a `try`
    # body, a handler, a `with` body, a `match` arm), since a local of any
    # of them dies at its closing brace.
    decl_block_depth: dict[str, int] = field(default_factory=dict)
    # Names a closure of this body captures (`liveness.closure_pinned_names`):
    # never moved, so an owning return of one copies.
    closure_pinned: frozenset[str] = frozenset()
    # Name -> (family, var_id) of every str/bytes view entry registered for
    # it in this body; a name bound in several blocks has several entries
    # that share one hoisted slot.
    view_ids_by_name: dict[str, list[tuple[ViewTypeFamily, int]]] = field(
        default_factory=dict)
    # The storage roots each live for-each variable iterates, as its own loop
    # bound it (None: nothing placeable), by name.
    loop_var_iter_roots: dict[str, 'set[str] | None'] = field(default_factory=dict)
    # `with ... as name` targets: they point into the manager's result, which
    # no borrow is recorded for.
    with_target_names: set[str] = field(default_factory=set)
    # What each binding of a name puts in its storage (`alias_rebind.BindKind`),
    # keyed by the binding node (var-decl, assign, walrus); the alias-rebind
    # storage pass reads it after the walk.
    bind_kinds: IdentityMap = field(default_factory=IdentityMap)
    # Every binding statement with an rvalue rebind of a reference local
    # (OWN), to the names it rebinds so (several for a tuple unpack or a
    # `match`'s captures): the sites the alias-rebind pass decides storage
    # at. Identity-keyed so the nested-def state deep copy keeps the real
    # statement objects.
    gate_sites: 'IdentityMap[TpyStmt, frozenset[str]]' = field(
        default_factory=IdentityMap)
    # The gate sites that bind a name already declared as a generator
    # object, to what the new frame borrows (None: nothing): the pass
    # rejects one that rebinds and cannot be rebuilt in place.
    frame_rebind_sites: IdentityMap = field(default_factory=IdentityMap)
    # What each generator-object local's bindings borrow, unioned over
    # every binding: the storage roots (None for a temporary) and whether
    # every binding was one plain call, whose temporaries a resumable frame
    # lifts ahead of the local. None when some binding's borrows cannot be
    # traced; readers reject then.
    frame_local_roots: 'dict[str, tuple[frozenset[str | None], bool] | None]' = field(
        default_factory=dict)
    # Every binding of each frame-holding local, in program order: where
    # its frames come from, and where diagnostics point.
    frame_binding_nodes: 'dict[str, list[TpyExpr | TpyStmt]]' = field(
        default_factory=dict)
    # A generator-object local bound from another one (`h = g`): the same
    # object, so its source must be declared before it and outlive it.
    frame_alias_sources: dict[str, str] = field(default_factory=dict)
    # Every frame-holding local a plain function keeps in its loop body's
    # C++ block (not declared in front of the loop by a read after it):
    # gone at the pass end.
    pass_scoped_frames: 'dict[str, TpyStmt]' = field(default_factory=dict)
    # Generator locals an `if` / `with` / `match` block keeps although a
    # read after it would need them declared in front of it (what they
    # borrow does not outlive the body): why, and the block's name. A read
    # after the block is an error.
    block_closed_frames: 'dict[str, tuple[str, str]]' = field(
        default_factory=dict)
    # Locals whose sole binding is a fresh constructor call of their exact static
    # type (never rebound -- field mutation doesn't count). Their dynamic type is
    # provably their static type, so the polymorphic-slicing guard may move them
    # into an owned poly slot (`Box[P]`) without slicing, exactly like a
    # fresh-rvalue ctor at the store site.
    current_fresh_ctor_locals: set[str] = field(default_factory=set)
    # Fresh str/bytes view tuple-unpack targets, candidates for owned-promotion
    # if they later get hoisted out of a branch (a view would then outlive its
    # source __tup temp / branch-local by-ref source). Consumed at the
    # branch-predecl sites. Per-function; reset with the prescan sets.
    tuple_unpack_view_targets: set[str] = field(default_factory=set)
    current_aug_assigned_vars: set[str] = field(default_factory=set)
    # alias -> source for locals initialized from a bare name (prescan
    # alias_sources): the whole-object borrowers last-use liveness models.
    current_alias_sources: dict[str, str] = field(default_factory=dict)
    # alias -> root for locals initialized from a field/subscript chain
    # (prescan chain_alias_sources): the borrowers into the root's storage
    # that last-use liveness models.
    current_chain_alias_sources: dict[str, str] = field(default_factory=dict)

    # --- Definite-assignment tracking ---
    definitely_assigned: set[str] = field(default_factory=set)
    # Assigned, but by a loop body whose local is still pending (not in scope
    # yet, so not spellable in `definitely_assigned`). Same lattice: it merges
    # with `definitely_assigned` at every branch join, so a loop in only one
    # arm leaves the name maybe-unassigned and the promoting read rejects.
    loop_bound_assigned: set[str] = field(default_factory=set)
    init_terminated: bool = False
    narrowed_types: dict[str, TpyType] = field(default_factory=dict)
    # While a `while` head is analyzed: the names its body rebinds, whose
    # flow facts decide no test of the head (`dead_arms.decided_truth`).
    head_kills: frozenset[str] = frozenset()
    # The locals bound exactly once, to a literal or `None`: the value each
    # holds wherever it is bound (`dead_arms.name_values`).
    constant_locals: dict[str, LiteralValue] = field(default_factory=dict)
    # The decided ternaries, `and` / `or` and value-position tests of the
    # statements under analysis, each with the expression or statement
    # holding it and the node taking its place: its live part, or its bool
    # literal (`ExpressionAnalyzer.queue_live_part`, read back by
    # `live_part`). Keyed by the decided node: every argument receive asks
    # it; insertion order is what a statement's exit rolls back by.
    decided_rewrites: IdentityMap = field(default_factory=IdentityMap)

    # --- Reassignment inference tracking ---
    unresolved_none_vars: set[str] = field(default_factory=set)
    write_history: dict[str, list[tuple[TpyType, TpyExpr, TpyStmt]]] = field(default_factory=dict)
    authoritative_types: dict[str, TpyType] = field(default_factory=dict)
    authoritative_type_lines: dict[str, int] = field(default_factory=dict)

    # --- Pending numeric locals (tpyc/sema/pending_num.py) ---
    # The prescan's literal-seeded locals; each gets a cell at its first
    # binding. The cells themselves live on the context, not here: a
    # settle inside a rolled-back trial must stay settled, as the scope it
    # publishes to does.
    pending_num_names: frozenset[str] = frozenset()
    # The prescan's excluded names: a local bound through one of those forms
    # is never pending, derived included.
    pending_num_excluded: frozenset[str] = frozenset()
    # The prescan's other locals bound more than once (`LiteralLocals.rebound`).
    pending_num_rebound: frozenset[str] = frozenset()
    # The prescan's literals of each local: a literal-seeded one's integer
    # literals, pending or not, are what an annotation of it must hold; the
    # values of one every binding of which stores a literal are what a
    # `Literal` slot admits of it.
    literal_locals: LiteralLocals = field(default_factory=LiteralLocals)
    # The prescan's first bindings (`scan_first_bindings`): per local, the
    # statements -- one, or the sibling arms that bind it together -- whose
    # values declare its type. Read when an arm joins a group's cell and
    # when an annotation stands past the first binding.
    first_bindings: dict[str, tuple[TpyStmt, ...]] = field(default_factory=dict)
    # The locals an annotation on one of several statements binding them
    # first declares for the whole body
    # (`StatementAnalyzer._declare_group_annotations`).
    group_declared: frozenset[str] = frozenset()
    pending_cell_of: dict[str, int] = field(default_factory=dict)
    # The element cells of the function's list literals (their ids): the
    # cells no local name owns, settled and dropped with the others.
    pending_elem_cids: list[int] = field(default_factory=list)
    # The cells of earlier declarations a later one of the same name took
    # the name from, settled and dropped with the others.
    pending_unowned_cids: list[int] = field(default_factory=list)
    # Operations and conversions over pending values, resolved at settle.
    pending_num_deferred: list['DeferredIntOp'] = field(default_factory=list)
    # Types recorded at a value that holds a row (a call's signature at the
    # list's element, a local bound to a row): the type and its recorder,
    # called again with the type once the rows' list types are resolved,
    # which is after the settle (`PendingNums.when_elem_known`).
    after_list_resolution: list[tuple['TpyType', Callable[['TpyType'], None]]] = field(default_factory=list)
    # The body's comparisons, membership tests and loops, whose records are
    # written once the body settled (`OperationRecorder.write_records`).
    pending_operations: 'list[PendingOperation | PendingLoop]' = field(
        default_factory=list)
    # Those over a local of the enclosing function whose type that function
    # decides: it takes them over when this body ends.
    enclosing_operations: 'list[PendingOperation | PendingLoop]' = field(
        default_factory=list)
    # The list literals handed out undecided to a slot declared as a typed
    # container in the statement under analysis, with the node: the slot's
    # coercion decides each, and the statement's end any it did not reach.
    # Per function state: a body analyzed inside the statement (a generator
    # expression's) neither decides nor adds to the statement's own.
    awaiting_container: list[tuple[int, 'TpyExpr']] = field(default_factory=list)
    # Conversion placeholders that settled to none, spliced out at the end.
    pending_num_splices: list[TpyExpr] = field(default_factory=list)
    # Each value read of an INT type parameter with the conversion to the
    # default int that takes its place at the end (the parent sink stored
    # the name before the read's own node could exist).
    int_tparam_reads: list[tuple[TpyExpr, TpyExpr]] = field(default_factory=list)

    # --- Global declaration tracking ---
    global_declarations: set[str] = field(default_factory=set)

    # --- Nested def tracking ---
    in_nested_def: bool = False
    nested_def_name: str | None = None
    # Inside a nested-def analysis: the first literal id handed out in it. A
    # pending container literal below it belongs to an ENCLOSING function,
    # whose end -- not this nested def's -- settles its type.
    nested_def_first_literal: int = 0
    # Inside a nested-def analysis: 'self' in outer_scope_locals is the
    # enclosing METHOD's receiver (not an ordinary local named self), so
    # assignment sites can reject rebinds with the receiver message.
    outer_self_is_receiver: bool = False
    # Inside a generator expression's frame: the source's iteration loans on
    # storage the body also names -- a capture or a module global -- which
    # the frame's own loop holds next to its loan on the source param, since
    # the two names reach one container.
    genexpr_source_loans: tuple[tuple[StorageKey, LoanInfo], ...] = ()
    # Inside a nested-def analysis: the enclosing function's locals whose
    # binding reaches the def, and those of them assigned on every path
    # there -- only these read before the body assigns them.
    outer_scope_locals: set[str] = field(default_factory=set)
    outer_assigned_locals: set[str] = field(default_factory=set)
    current_nonlocal_names: set[str] = field(default_factory=set)
    # The names the enclosing function DECLARES (an annotation or a
    # parameter): a `nonlocal` store that narrows into one converts with no
    # warning, as a store in the enclosing function does.
    enclosing_declared_names: set[str] = field(default_factory=set)
    # The annotated ones among them, with the annotation's line: a
    # `nonlocal` store into one is refused when it narrows, as a store in
    # the enclosing function is.
    enclosing_annotation_lines: dict[str, int | None] = field(
        default_factory=dict)
    # The line of each enclosing local's first binding, where an annotation
    # that declares it goes.
    enclosing_binding_lines: dict[str, int] = field(default_factory=dict)
    # The enclosing function's names bound only in a loop that has ended
    # at the def (its pending loop locals), each with the line of the
    # binding loop's header.
    enclosing_loop_bound_lines: dict[str, int | None] = field(
        default_factory=dict)
    # The enclosing function's for-each loop variables live at the def, its
    # locals some binding so far re-pointed at existing storage, and its
    # non-value parameters (at their types): a `nonlocal` rebind of one is
    # held to the enclosing function's rules.
    enclosing_loop_vars: set[str] = field(default_factory=set)
    enclosing_borrowing_names: set[str] = field(default_factory=set)
    enclosing_nonvalue_params: dict[str, TpyType] = field(
        default_factory=dict)
    # Union of nonlocal targets across all nested defs analyzed so far in
    # this function: any later call may invoke such a closure and rebind
    # these names, so check-elision facts for them die at every call site.
    closure_written_names: set[str] = field(default_factory=set)
    # Field paths and receivers (the enclosing scope's spellings) the nested
    # defs analyzed so far write through: any later call may run one. A
    # stored path maps to the type every store keeps its slot at (None: some
    # store may write None), decided at the def site, where the stores are
    # analyzed -- so a fact on the slot that type matches survives a call.
    closure_mutated_paths: dict[str, TpyType | None] = field(
        default_factory=dict)
    closure_mutated_receivers: set[str] = field(default_factory=set)
    # Every nested def this body binds, per name in source order (which one
    # a read reaches is `visible_nested_def`, from the lexical structure).
    nested_def_nodes: dict[str, list['TpyNestedDef']] = field(
        default_factory=dict)
    # The nested defs an escape site hands out (a `return`, a read at a
    # `Callable` slot), by node. Lambdas are not in it: one escapes by its
    # position (`_escaping_closures`).
    nested_def_escapes: IdentitySet = field(default_factory=IdentitySet)
    # Per closure (def or lambda): the nested defs of this body it captures,
    # by captured name, resolved where the closure is written.
    closure_captured_defs: IdentityMap = field(default_factory=IdentityMap)
    # The namespace level this scope's own bindings land in. `current_ns`
    # walks DOWN into a lambda/comprehension child and UP to the module, so
    # this is the boundary that says whether a name is bound HERE.
    own_ns: 'Namespace | None' = None
    # The constant initializer under analysis, whose reads are admitted
    # where they resolve (`SemanticContext.constant_reads`); a function state
    # made inside it (a generator expression's) inherits it.
    constant_reads: 'ConstantReads | None' = None
    # The default under analysis (`DefaultJudge.analyze`): its refusal of a
    # call to an Iterator-declared user function
    # (`SemanticContext.refuse_constant_call`). Inherited like
    # `constant_reads`.
    default_call_refusal: SemanticError | None = None
    # Mutation marks attempted while analyzing a nested-def body (recorded on
    # the NESTED tracking state, which is otherwise discarded on restore).
    # _analyze_nested_def replays the captured, nonlocal and receiver subset
    # into the enclosing state so closure mutations reach the method's
    # const/param-mutation facts.
    nested_mutation_marks: list[NestedMutationMark] = field(default_factory=list)

    # --- Per-local escape/ownership provenance (see BindingProvenance) ---
    # One record per local; absent name == default. Mutate only via the
    # bp_* helpers below so all-default records stay pruned (the lattices in
    # flow_facts rely on absent == default).
    binding_provenance: dict[str, BindingProvenance] = field(default_factory=dict)
    # Loop vars / next() results bound from a frame-slot-rooted borrow yield
    # (a generator / genexpr / Iterator[T] source, T non-value): the borrow is
    # valid only until the next iteration step (the generator frame slot is
    # overwritten on each __next__()), so retaining it past the step is unsound.
    # These are kept OUT of the safe-to-return provenance and rejected at escape
    # sites beyond the step (return / store / container insert / closure
    # capture); a yield relays the step and is no such escape.
    # Active only during the consuming loop body (added before, discarded after).
    # An open-`T` element counts as the borrow its reference instantiation
    # makes, as the concrete twin's does.
    ephemeral_borrow_vars: set[str] = field(default_factory=set)
    # Borrow-yield rooting checks deferred past body analysis: a yielded
    # frame-resident local is a valid borrow root only once
    # `func.generator_locals` exists, and a callee's `return_borrows_from`
    # only once the callee's body is analyzed -- so they run with the
    # component's other settled facts (`deferred_yield_root_checks`).
    # Entries are (yielded_expr, elem_type, loc).
    pending_yield_root_checks: list[tuple[TpyExpr, TpyType, 'SourceLocation | None']] = field(default_factory=list)
    # Return/yield dangling checks over a str/bytes local whose storage the
    # deduction has not settled yet. A use must not be what decides the
    # storage, so the check waits for the post-body drain
    # (`TypeCompatibility.drain_deferred_escape_checks`) and then asks
    # `view_storage_verdict` for the settled answer.
    # Entries are (returned_expr, return_type, loc, source_type, for_yield).
    pending_view_storage_checks: list[
        tuple[TpyExpr, TpyType, 'SourceLocation | None', TpyType, bool]
    ] = field(default_factory=list)
    non_null_ptr_vars: set[str] = field(default_factory=set)
    # Narrowing accumulated during a single statement's expression analysis;
    # flushed into non_null_ptr_vars at the statement boundary. Deferred so
    # sibling accesses within an unspecified-order expression (e.g. `p.x + p.y`,
    # `p.x = p.x + 1`) keep their individual checks -- C++ leaves arithmetic
    # and RHS-vs-LHS sub-expression order unspecified (C++17 only sequences
    # RHS-before-LHS for the whole assignment, not for sub-expressions),
    # so within-statement elision would be unsafe.
    pending_non_null_ptr_vars: set[str] = field(default_factory=set)

    # --- Consumed variable tracking ---
    consumed_vars: set[str] = field(default_factory=set)
    # The last consumption of each name: its cause and the read that made it.
    consume_causes: dict[str, tuple[ConsumeCause, TpyName]] = field(
        default_factory=dict)
    # Every traversal consumption in body order: a region's slice is what a
    # point control reaches from anywhere in the region may find consumed.
    consume_log: list[str] = field(default_factory=list)
    # For a nested def's body, the enclosing names it reads
    # (`liveness.nested_def_free_names`): the closure may run any number of
    # times, so each read of one may repeat.
    nested_free_names: frozenset[str] = frozenset()

    # Owned-erased coroutine locals bound in this body and not read since
    # (any read clears the entry -- every legal read is a consumption or a
    # manual-driving borrow). Survivors warn at body end: a bound coroutine
    # never consumed is destroyed without running.
    unread_coro_locals: dict[str, 'TpyStmt'] = field(default_factory=dict)

    # Bound concrete coroutine locals a method call may have started (the
    # hand-driven `c.__poll__(w)`), with that call's line. A started frame
    # holds pointers into itself, so it may no longer be moved -- into a
    # task, an Own slot, or another name. Never cleared: a rebind on one
    # path does not make every path's object unstarted.
    started_coro_locals: dict[str, int] = field(default_factory=dict)

    # --- Variable declaration tracking (per-function) ---
    var_decl_by_name: dict[str, 'TpyVarDecl'] = field(default_factory=dict)
    # Per name, every binding that starts the local -- a walrus, an unpack
    # target -- and every declaration, which a later block may repeat
    # (`var_decl_by_name` keeps one per name), with the type it bound: what
    # `note_opt_trait_slots` asks once the body's types settle, and the
    # declaration sites a loop head looks up (`_declaration_in_scope`).
    fresh_bindings: dict[str, list[tuple['TpyStmt | TpyExpr',
                                         'TpyType | None']]] = (
        field(default_factory=dict))
    # Where the body places its locals (`tpyc.placement`).
    placement: PlacementTable = field(default_factory=PlacementTable)
    # Whether the generator yields a `T | None` ternary straight into its
    # yield slot: there its arms take the trait form, which
    # `note_opt_trait_slots` then records as the body's yielded value.
    yields_ternary: bool = False

    # --- Integer value range tracking ---
    value_ranges: dict[str, 'ValueRange'] = field(default_factory=dict)

    # --- Borrow tracking ---
    borrow_tracker: BorrowTracker = field(default_factory=BorrowTracker)

    # --- Parameter mutation inference ---
    current_param_names: set[str] = field(default_factory=set)
    current_param_name_to_idx: dict[str, int] = field(default_factory=dict)
    current_mutated_param_names: set[str] = field(default_factory=set)
    # The params among them some mark writes other than through their
    # structural protocol (`MarkRequest.protocol_only`).
    current_nonprotocol_mutated_param_names: set[str] = field(
        default_factory=set)
    # Params a receiver call may mutate, left to Phase 2 (the receiver call
    # edge): kept out of the direct facts Phase 2 starts from, but in the
    # initial estimate, which a reader before Phase 2 takes as the callee's
    # facts and which must therefore not under-approximate.
    current_receiver_deferred_param_names: set[str] = field(default_factory=set)
    # Method type params whose `U: T` bound was used representationally in the
    # body (e.g. `Ptr[U] -> Ptr[T]` coercion). Drained to FunctionInfo at body
    # end; codegen reads it at call sites to decide adapter-wrap for structural
    # conformers.
    current_representational_params: set[str] = field(default_factory=set)
    current_rebound_params: set[str] = field(default_factory=set)
    current_call_edges: list = field(default_factory=list)
    current_self_mutated: bool = False
    current_self_struct_mutated: bool = False
    current_struct_mutated_param_names: set[str] = field(default_factory=set)
    # Params (and "self") written THROUGH what they lend: a loop variable
    # over them, an element or field borrow off them.
    current_elem_mutated_param_names: set[str] = field(default_factory=set)
    current_returned_param_names: set[str] = field(default_factory=set)
    # The subset of what the return lends that is the param's OWN storage,
    # reached without stepping through a `Ptr` / borrowing view; const
    # inference reads it, lifetime checks read the set above.
    current_storage_returned_param_names: set[str] = field(default_factory=set)
    current_consumed_own_params: set[OwnSlot] = field(default_factory=set)
    # A local that took what an Own param moved out -> the slot its consume
    # credits. A rebind of the local drops its entry.
    own_consume_aliases: dict[str, OwnSlot] = field(default_factory=dict)
    # Params whose address has been observed escaping into a mutable Ptr[T]
    # field via `FIELD = PARAM`. Finalized to FunctionInfo.addr_escapes_params
    # at body-analysis end; consumed by param-signature codegen to suppress
    # the `const T&` default so the `&param -> T*` store type-checks.
    current_addr_escape_param_names: set[str] = field(default_factory=set)
    # Params whose address is stored into a `Ptr[readonly[T]]` field: kept
    # past the call as the mutable ones are, but a `const T&` still takes it.
    current_readonly_addr_escape_param_names: set[str] = field(default_factory=set)
    # The params of either set above stored into a field of an object other
    # than `self`.
    current_foreign_addr_escape_param_names: set[str] = field(default_factory=set)
    # Awaited sub-frame FunctionInfos for Send/Sync frame classification
    # (sema/frame_traits.py). A None entry is an await whose operand frame sema
    # cannot classify (Task / structural awaitable) -- forces non-Send.
    current_awaited_subframes: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.borrow_tracker.binder_of = self.binding_site

    def binding_site(self, name: str) -> object:
        """The binding site a read of `name` here resolves to
        (`Scope.binders`: a for statement, a comprehension clause, a
        loop-head unpack, a `with` / `except` / `match` capture; the lambda
        of a lambda parameter), or None for a parameter, a local or the
        receiver. A loop variable an
        enclosing function binds is found past a nested def's root: a write
        through the capture writes that binding. A loan names the binding it
        was taken from (`LoanInfo.source_sites`), so nothing asks for a
        binding whose scope has closed."""
        scope = self.current_scope
        while scope is not None and name not in scope.bindings:
            scope = scope.parent
        if scope is None:
            return None
        binder = scope.binders.get(name)
        # A lambda's parameter is the lambda's binding, never the enclosing
        # function's same-named parameter.
        return binder if binder is not None else scope.lambda_node

    def __deepcopy__(self, memo: dict) -> 'FunctionTrackingState':
        # A snapshot owns the facts, not the structures the whole compilation
        # shares: the parse tree and the registry's function records are not
        # state to roll back, so a save must never clone one. Seeding the
        # memo carries them over by identity while the containers around them
        # still copy deeply -- the same argument `IdentityMap.__deepcopy__`
        # makes for identity KEYS. `LIVE_HANDLE_FIELDS` are shared structure
        # by the same principle, one level up: the enclosing analysis goes on
        # binding into that scope and those namespaces, so the field carries
        # the object itself rather than a copy seeded from its contents.
        new = self.__class__.__new__(self.__class__)
        memo[id(self)] = new
        attrs = vars(self)
        seed_identity_objects(attrs, memo)
        for name, value in attrs.items():
            if name in LIVE_HANDLE_FIELDS:
                setattr(new, name, value)
            else:
                setattr(new, name, deepcopy(value, memo))
        return new

    def rebinds_keep_ownership(self, name: str) -> bool:
        """Whether local `name` is owning (`owns_whole`): no binding of it
        re-points it at existing storage, so a last use may move out of
        what it holds. A hoisted local is a pointer slot no use moves out
        of."""
        return name not in self.hoisted_vars and self.owns_whole(name)

    def nonowning_bind(self, name: str) -> 'NonOwningBind | None':
        """The ownership fact for LOCAL `name` as recorded so far
        (`NonOwningNotes.local`); None where no binding borrows."""
        entry = self.nonowning_sites.get(name)
        return entry.local if entry is not None else None

    def owns_whole(self, name: str) -> bool:
        """The ownership fact for local `name` as recorded so far: no
        binding made it refer to existing storage as a whole (some tuple
        elements may still be borrowed -- `nonowning_elems`)."""
        rec = self.nonowning_bind(name)
        return rec is None or rec.elems is not None

    def nonowning_elems(self, name: str, arity: int) -> frozenset[int]:
        """The elements of tuple local `name` some binding so far borrows
        (every one when a binding borrows the whole tuple)."""
        rec = self.nonowning_bind(name)
        return rec.direct_elems(arity) if rec is not None else frozenset()

    def nonowning_line(self, name: str,
                       path: ElemPath | None = None) -> int | None:
        """The line of the first binding that made local `name` non-owning
        (wholly or at a top-level element; at element `path`, when given --
        the fact keeps one line, a binding borrowing deeper names it only
        when no binding borrows directly), None where it owns."""
        rec = self.nonowning_bind(name)
        if rec is None:
            return None
        if path is not None:
            return rec.line_at(path) if rec.borrowed_paths((path,)) else None
        return rec.line if rec.borrows_direct() else None

    # --- BindingProvenance accessors ---
    # Reads default-fill from an absent name; writes go through _bp_update,
    # which prunes a record back to absence once every field is default so
    # "absent == default" holds for the flow-merge lattices.

    def _bp_update(self, name: str, **changes: object) -> None:
        cur = self.binding_provenance.get(name, _DEFAULT_PROVENANCE)
        new = replace(cur, **changes)
        if new == _DEFAULT_PROVENANCE:
            self.binding_provenance.pop(name, None)
        else:
            self.binding_provenance[name] = new

    def bp_is_param_derived(self, name: str) -> bool:
        bp = self.binding_provenance.get(name)
        return bp is not None and bp.param_derived

    def bp_is_safe_to_return(self, name: str) -> bool:
        bp = self.binding_provenance.get(name)
        return bp is not None and bp.safe_to_return

    def bp_set_param_derived(self, name: str, value: bool) -> None:
        # param_derived implies safe_to_return (BindingProvenance invariant):
        # raising param also raises safe so the two can't diverge at a setter.
        if value:
            self._bp_update(name, param_derived=True, safe_to_return=True)
        else:
            self._bp_update(name, param_derived=False)

    def bp_set_safe_to_return(self, name: str, value: bool) -> None:
        # Clearing safe must clear param too, or the implication above breaks.
        if value:
            self._bp_update(name, safe_to_return=True)
        else:
            self._bp_update(name, safe_to_return=False, param_derived=False)

    def bp_add_loop_var_provenance(self, name: str) -> None:
        self._bp_update(name, param_derived=True, safe_to_return=True)

    def bp_remove_loop_var_provenance(self, name: str) -> None:
        self._bp_update(name, param_derived=False, safe_to_return=False)

    def bp_owns_fresh_idxs(self, name: str) -> frozenset[int]:
        bp = self.binding_provenance.get(name)
        return bp.owns_fresh_idxs if bp is not None else frozenset()

    def bp_is_owning_storage(self, name: str) -> bool:
        bp = self.binding_provenance.get(name)
        return bp is not None and bp.owning_storage

    def bp_copy_into_own_idxs(self, name: str) -> frozenset[int]:
        bp = self.binding_provenance.get(name)
        return bp.copy_into_own_idxs if bp is not None else frozenset()

    def bp_set_tuple_member(
        self,
        name: str,
        *,
        owns_fresh_idxs: frozenset[int],
        owning_storage: bool,
        copy_into_own_idxs: frozenset[int],
        borrow_source_roots: frozenset[SitedKey],
    ) -> None:
        # All tuple-member hazard fields are (re)derived together per
        # binding -- replacing them atomically preserves the rebind discipline
        # (`t = t` re-installs its own facts) while leaving the return-safety
        # fields, managed separately, untouched.
        self._bp_update(
            name,
            owns_fresh_idxs=owns_fresh_idxs,
            owning_storage=owning_storage,
            copy_into_own_idxs=copy_into_own_idxs,
            borrow_source_roots=borrow_source_roots,
        )

    def bp_borrow_source_roots(self, name: str) -> frozenset[SitedKey]:
        bp = self.binding_provenance.get(name)
        return bp.borrow_source_roots if bp is not None else frozenset()


def _snapshot_verdict(value: object) -> 'str | None':
    if is_parse_node(value) or isinstance(value, (
            FunctionInfo, PendingOperation, PendingLoop)):
        return SHARE
    if isinstance(value, (TpyType, StorageKey)):
        return SKIP
    return None


def seed_identity_objects(value: object, memo: dict) -> None:
    """Map every object under `value` that must NOT be cloned to ITSELF, so a
    `deepcopy` through `memo` hands the original back.

    Three kinds qualify. Parse nodes: the tree the analysis reads, which no
    snapshot owns. Registry `FunctionInfo`s: the call-graph objects Phase-2
    mutation propagation reads facts off BY IDENTITY, reached from a state
    through a call edge. Pending operations: nothing writes to one, and a
    body saves all it has so far at each nested def. `TpyType`s are skipped
    -- shared, possibly cyclic, and nothing keys on their identity.
    """
    seed_identity(value, memo, _snapshot_verdict)


# FunctionTrackingState fields holding the LIVE handles of the enclosing
# analysis, which a restore has to hand back UNCHANGED -- so
# `FunctionTrackingState.__deepcopy__` carries the objects themselves over,
# not copies of them. A save/restore pair isolates what a nested def or a
# trial WRITES, and neither ever binds into these: both open a child scope and
# a child namespace first, and both install their own function node. A clone
# instead becomes the live object at the restore, so every binding made AFTER
# it lands where nothing else looks -- a local declared after a lambda trial
# never reaches `_collect_generator_locals`' `local_ns`, and its frame slot is
# never emitted -- and every consumer keying on the function NODE by identity
# (the generic-yield settle's parked entry, `_is_frame_resident_local` reading
# `generator_locals`) writes to or reads from a node sema and codegen do not
# hold. `own_ns` belongs here for a further reason: `resolve_name`
# recognizes the scope's own namespace level by IDENTITY along `current_ns`'s
# parent chain, so a cloned one is never reached -- a read the function's own
# barrier stopped would then be taken for one an enclosing function's did.
LIVE_HANDLE_FIELDS = frozenset((
    'current_scope', 'current_ns', 'current_function', 'own_ns',
    # The refusal it records outlives an overload trial's restore.
    'constant_reads',
))


@dataclass
class ConstantReads:
    """A module `Final` / class-constant initializer under analysis, which
    reads only literals, callees and the constants `kinds` admits declared
    before `at` (`SemanticContext.check_constant_read`). `root` is the
    namespace level the initializer is analyzed in: a binding below it (a
    lambda parameter, a comprehension variable) is the initializer's own.
    `scope_record` is the class whose body holds a class constant. `init`,
    `label` and `where` word the refusal; `refusal` is the first one, raised
    again once the initializer's analysis ends, whatever caught it.
    `runtime_reads` are the admitted name reads of a `Final` computed at
    program start (`ConstantDecl.runtime`)."""
    kinds: frozenset[ConstantKind]
    at: 'SourceLocation | None'
    root: 'Namespace | None'
    scope_record: str | None
    init: 'TpyExpr'
    label: str
    where: 'TpyStmt | SourceLocation'
    refusal: SemanticError | None = None
    runtime_reads: IdentitySet = field(default_factory=IdentitySet)

    def admits(self, decl: ConstantDecl | None) -> bool:
        """Whether a binding declaring `decl` is a constant this initializer
        may read: one of its kinds, declared before it."""
        return (decl is not None and decl.kind in self.kinds
                and binds_before(decl.loc, self.at))

    def holds(self, owner: 'Namespace | None') -> bool:
        """Whether namespace level `owner` is the initializer's root or
        one past it, whose bindings the rule decides."""
        ns = self.root
        while ns is not None:
            if ns is owner:
                return True
            ns = ns.parent
        return owner is None


# `_final_referent`'s default: the read's name is looked up where it is read.
_LOOKUP = object()


def _published(owner: object, value_fact: 'Fact[object]') -> object:
    """A folded-value fact of `owner`, NO_VALUE while unpublished (a
    constant that folds to none, or not typed yet)."""
    return (getattr(owner, value_fact.attr)
            if is_published(owner, value_fact) else NO_VALUE)


def nonconstant_message(label: str, name: str | None, *, whole: bool,
                        imported_from: str | None,
                        native: bool = False, unbound: bool = False) -> str:
    """The refusal of constant initializer `label` reading `name` (None: a
    sub-expression no name spells), `whole` when the read is the whole
    initializer, `imported_from` when the name is imported from there,
    `native` when it names a native constant (`ConstantKind.NATIVE`),
    `unbound` when it names a constant the module declares only after."""
    prefix = f"{label} requires a compile-time constant initializer"
    if name is None:
        return prefix
    if unbound:
        return f"{prefix}; '{name}' is bound only later in the module"
    if imported_from is not None:
        return (f"{prefix}; cross-module Final references are not yet "
                f"supported ('{name}' is imported from '{imported_from}')")
    if native:
        return (f"{prefix}; '{name}' is a native constant, whose value is "
                f"not known at compile time")
    if whole:
        return prefix
    return f"{prefix}; '{name}' is not a Final constant"


@dataclass
class OpenCallArgs:
    """The arguments of one call under analysis that its candidates are
    scored against, or a generic callee's type parameters are inferred
    from, before any parameter decides them: a container argument whose
    leaves are still open is handed over open (`PendingNums.adaptive_view`)
    unless the winner receives it at a parameter it declares, and its
    cells are collected, to be settled when the call ends if nothing
    decided them. `resolved` says the parameters the call resolved -- a
    generic candidate's (`overloads.call_resolves_param`) -- decide such an
    argument where they are a view (`Iterable[T]`); a declared view
    converts per element and decides nothing. `scored` says several
    candidates compete, so the winner receives the arguments after
    selection (`CallAnalyzer.receive_winner_args`). `source` is the call
    as written, which says where each of `nodes` binds on a candidate."""
    nodes: list['TpyExpr']
    resolved: bool
    scored: bool
    source: CallSource = field(default_factory=CallSource)
    cells: list['PendingNumCell'] = field(default_factory=list)
    # Which node handed over which of `cells`.
    handed: list[tuple['TpyExpr', list['PendingNumCell']]] = field(
        default_factory=list)
    # The argument the winner receives now at a parameter it DECLARES (a
    # non-generic winner's, a generic winner's `xs: Iterable[int64]` beside
    # `t: T`): it meets that slot as a declared one -- not handed over
    # open, not decided by a view.
    receiving: 'TpyExpr | None' = None
    # The candidates a scored call ranks its arguments against.
    candidates: list['FunctionInfo'] = field(default_factory=list)

    def declares_plainly(self, node: 'TpyExpr') -> bool:
        """Whether every candidate of this scored call takes argument `node`
        at a parameter that is neither a view nor names a type parameter:
        one that reads it through a protocol or binds a type parameter from
        it reads the type its own values give."""
        index = next((i for i, n in enumerate(self.nodes) if n is node), None)
        if not self.scored or index is None:
            return False
        src = self.source
        at = next((a for a in src.addresses if src.at(a) is node), None)
        if at is None:
            # An operand no call spells (an operator's): positional.
            src, at = CallSource(tuple(self.nodes)), index
        for f in self.candidates:
            bound = bind(src, f.params, f.name)
            i = bound.param_at(at) if isinstance(bound, ArgBinding) else None
            if i is None:
                continue
            t = unwrap_qualifiers(f.params[i].type)
            if is_protocol_type(t) or contains_type_param(t):
                return False
        return True

    def hands_over(self, node: 'TpyExpr') -> bool:
        """Whether argument `node` is handed over open."""
        return node is not self.receiving

    def resolves(self, node: 'TpyExpr | None') -> bool:
        """Whether the parameter that receives `node` -- or, asked of no
        node (a query), any parameter of the call -- is one the call
        resolved."""
        return self.resolved and (node is None or node is not self.receiving)

    def hand_over(self, node: 'TpyExpr',
                  cells: list['PendingNumCell']) -> None:
        self.cells.extend(cells)
        self.handed.append((node, list(cells)))

    def release(self, node: 'TpyExpr') -> None:
        """The winner takes `node` at a declared parameter: a call to it
        alone settles nothing of its when it ends -- whatever its slot
        leaves open (a Span's list, decided where its storage is) stays
        open as it would there."""
        released = {id(c) for n, cells in self.handed if n is node
                    for c in cells}
        self.cells = [c for c in self.cells if id(c) not in released]


# The test harness checks that no slot step writes a record at a slot that
# does not commit (`SemanticContext.assert_slot_effect`).
_ASSERT_SLOT_EFFECTS = bool(os.environ.get("TPY_ASSERT_SLOT_EFFECTS"))


class ProbeSlot(Enum):
    """The slot the expressions analyzed now meet
    (`SemanticContext.probe_slot`)."""
    # A committed slot -- a winner's receive, or no call at all.
    COMMITTED = auto()
    # An overload probe's slot, one a candidate is ranked or a type
    # parameter inferred at before the winner receives the arguments: the
    # step of a node open to its slot decides types only there
    # (`ExpressionAnalyzer.commits`).
    PROBE = auto()
    # A check that commits nothing -- a fallback candidate validated, a
    # compatibility query: every slot step decides types only.
    QUERY = auto()


@dataclass(frozen=True)
class GenericMethodRoute:
    """The resolution a generic method call's slot step infers its type
    parameters again from (`MethodAnalyzer.complete_generic_method_call`)."""
    method_info: object
    record_info: object
    class_subst: 'dict[str, TpyType | int]'


@dataclass(frozen=True)
class GenericCallRoute:
    """A function call whose callee's type arguments were inferred, which
    its slot step infers again from its arguments' records and the slot --
    through the builtin overload route
    (`CallAnalyzer._analyze_builtin_function_overloads`) when `builtin`, the
    route of the overload set rather than of its winner."""
    builtin: bool


@dataclass(frozen=True)
class GenericCtorRoute:
    """A generic record construction whose type arguments were inferred
    (`CallAnalyzer.infer_generic_construction`), which its slot step infers
    again from its arguments' records and the slot."""
    record_info: object


@dataclass(frozen=True)
class CompClauseRoute:
    """The element type each clause of a comprehension binds its targets
    to, in clause order: its slot step meets the element(s) in that
    scope."""
    elem_types: 'tuple[TpyType, ...]'


StepRoute = (GenericMethodRoute | GenericCtorRoute | GenericCallRoute
             | CompClauseRoute)


@dataclass(frozen=True)
class AnalysisRecord:
    """The one analysis of an expression (`SemanticContext.analysis_records`):
    the type it returned, `Own` / `Ref` kept, and the slot its slot step
    last met -- `at_probe_slot` when that slot did not commit
    (`SemanticContext.at_probe_slot`), where the step decided types only --
    and the route its slot step takes again, where the analysis chose one."""
    typ: TpyType
    slot: 'SlotHint | None'
    at_probe_slot: bool
    route: 'StepRoute | None' = None


class UnnamedHolder(Enum):
    """A refused tuple site's holder (`tuple_own_sites`) that has no name."""
    # Only a pointer handed out of an element, or an iterator over the
    # tuple, still refers to the element's object.
    POINTER_OR_ITERATOR = "pointer_or_iterator"


@dataclass(eq=False)
class HandleConsumer:
    """The consumer of an operand being analyzed -- an argument slot of a
    resolved call, the haystack of `in`, a loop's iterable -- which decides
    the receiver credit of a handle-lending call written as that operand
    (`receiver_lends_handle`): a handle passed straight into a readonly
    slot writes nothing through it, so its receiver keeps its access; any
    other consumer takes the credit the call gives on its own. `readonly`
    is None until the consumer resolves (`settle`); credits filed before
    then wait in `deferred`. A loop's iterable (`loop`) is reached only
    through the loop variable, whose writes climb to the receiver."""
    operand: 'TpyExpr'
    readonly: 'bool | None' = None
    loop: bool = False
    deferred: 'list[Callable[[], None]]' = field(default_factory=list)

    def credit(self, apply: 'Callable[[], None]') -> None:
        """File the receiver credit `apply` of the call this consumes."""
        if self.readonly is None:
            self.deferred.append(apply)
        elif not self.readonly:
            apply()

    def settle(self, readonly: bool) -> None:
        """The consumer resolved: apply what was filed unless it is a
        readonly slot."""
        self.readonly = readonly
        pending, self.deferred = self.deferred, []
        if not readonly:
            for apply in pending:
                apply()


# The analyzer's phases (`SemanticAnalyzer._advance_phase`), in order;
# `SemanticContext.completed_phase` holds the last one a module completed.
# Completing one of the last five is a fact seal (`facts.Seal`).
PHASE_NONE = 0
PHASE_BIND_IMPORTS = 1
PHASE_TYPES_SEALED: int = Seal.TYPES.phase  # type: ignore[assignment]
PHASE_REGISTER_SIGNATURES: int = Seal.SIGNATURES.phase  # type: ignore[assignment]
PHASE_EXPANDED: int = Seal.EXPANDED.phase  # type: ignore[assignment]
PHASE_ANALYZE_BODIES: int = Seal.BODIES.phase  # type: ignore[assignment]
PHASE_PHASE2_FIXPOINT: int = Seal.PHASE2.phase  # type: ignore[assignment]


def _callee_label(expr: 'TpyExpr', label: str) -> str:
    """A callable value's call as a diagnostic names it: its name, or the
    call that made it (`'mk(...)'`)."""
    if label != "<expr>":
        return f"'{label}'"
    callee = getattr(expr, "func", None) or getattr(expr, "obj", None)
    if isinstance(callee, TpyCall) and isinstance(callee.func, TpyName):
        return f"the result of '{callee.func_name}(...)'"
    return "a callable value"


@dataclass
class SemanticContext:
    """Shared state for all semantic analysis components.

    Per-function tracking state is held in ``func`` (FunctionTrackingState).
    Callers access it explicitly as ``ctx.func.<field>`` so the split between
    module-wide state and per-function state is visible at every use site.
    """

    # --- Core ---
    registry: TypeRegistry
    global_scope: Scope
    default_int_type: TpyType = field(default_factory=lambda: INT32)
    macro_registry: MacroRegistry | None = None

    # --- Per-function state ---
    # Accessed explicitly by callers as ``ctx.func.<field>``.
    func: FunctionTrackingState = field(default_factory=FunctionTrackingState)

    # --- Record context ---
    record_ctx: RecordContext = field(default_factory=RecordContext)

    # Per record, its `typing.overload` sets, (implementation, its stubs),
    # kept from the copy (`TypeRegistrar.copy_overload_sets`) to check the
    # stubs against the implementation once the record's `Self` resolves.
    overload_signature_sets: IdentityMap = field(default_factory=IdentityMap)

    # --- Type cache ---
    expr_types: IdentityMap = field(default_factory=IdentityMap)
    # Per committed call site (a call, or an operator or subscript answering
    # as one), what it writes through each callee slot (`CallArgWrites`),
    # decided once where it is committed (`CallAnalyzer.call_writes`).
    call_arg_writes: 'IdentityMap[object, CallArgWrites]' = field(
        default_factory=IdentityMap)
    # Per expression, its one analysis (`AnalysisRecord`): a node met again
    # is not analyzed again -- it hands back what it returned, or, when its
    # analysis depends on the slot it meets, runs only that slot step
    # (`ExpressionAnalyzer.reenter`).
    analysis_records: IdentityMap = field(default_factory=IdentityMap)
    # Per comparison and membership test, and per loop and comprehension
    # clause, which function it runs; read through `operation` and `loop`.
    operations: (
        'IdentityMap[TpyBinOp | TpyForEach | TpyComprehensionGenerator,'
        ' Comparison | LoopSteps]') = field(default_factory=IdentityMap)
    # The slot the expressions analyzed now meet: where it is not the
    # committed one, a slot step decides types only -- the ownership
    # records, coercions and pending settlements wait for the committed
    # slot (`slot_step_commits`).
    probe_slot: ProbeSlot = ProbeSlot.COMMITTED
    # Installed by the expression analyzer: whether the slot step running
    # now at a PROBE slot writes its records -- not the step of a node open
    # to its slot (`ExpressionAnalyzer.commits`).
    probe_step_commits: 'Callable[[], bool] | None' = None
    var_types: IdentityMap = field(default_factory=IdentityMap)
    # Per tuple binding (a var-decl, an assignment to a name, a walrus), the
    # elements it holds as objects of its own (`alias_rebind.tuple_elem_owned`):
    # the alias-rebind pass, the module-level park, the inline-element layout
    # and the frame's tuple slot all read the one verdict.
    tuple_elem_owned: IdentityMap = field(default_factory=IdentityMap)
    # Each tuple rebind site inside a body whose verdict is OWN, with the
    # name still holding what it would overwrite, an `UnnamedHolder` when
    # nothing named does, or None for storage the name does not own. A
    # frame, an `Own` parameter and a loop variable have no OWN storage for
    # such a site yet; their lowering reports it.
    tuple_own_sites: IdentityMap = field(default_factory=IdentityMap)
    # A tuple rebind site's per-element verdict: one entry per element, None
    # where the binding does not own it, else the storage the element's new
    # object takes. Sema records none -- every owned element takes storage
    # of its own (OWN) until MIR proves reusing the old one safe.
    tuple_elem_storage: IdentityMap = field(default_factory=IdentityMap)
    # Per function, every name's plain bindings (`tuple_name_bindings`).
    tuple_bindings_by_func: IdentityMap = field(default_factory=IdentityMap)
    # Per function, its pointer tuples once final (`pointer_tuple_names`),
    # the owners and excluded names its own post-body pass found, and the
    # declared-slot checks of its rebinds made before its final set was
    # computed (`ParkedRebind`). The checks sit here, each with its parked
    # state, rather than on the function state, which a nested def's scope
    # exit discards before the outermost body ends.
    pointer_tuples_by_func: IdentityMap = field(default_factory=IdentityMap)
    pointer_tuple_seeds: IdentityMap = field(default_factory=IdentityMap)
    # Each analyzed body's function state, kept for the checks run after
    # its enclosing body (`_refuse_outliving_captures`).
    function_states: IdentityMap = field(default_factory=IdentityMap)
    pending_pointer_tuple_rebinds: IdentityMap = field(
        default_factory=IdentityMap)
    # The fresh arguments a compound statement's head keeps until the
    # statement ends (`keep_head_arguments`): the one verdict the dangle
    # warnings, the frame builder and the THIR lowering read.
    head_kept_args: IdentitySet = field(default_factory=IdentitySet)
    # The borrows out of kept arguments a head makes (`make(2).get()` with
    # `make(2)` kept): they live as long as what they borrow from.
    head_kept_borrows: IdentitySet = field(default_factory=IdentitySet)
    # The fresh objects of a head (a `with` manager, a receiver at any depth
    # of the chain it borrows from) a name the statement binds and reads
    # after it borrows: storage that must outlive the statement's scope.
    head_enclosed_roots: IdentitySet = field(default_factory=IdentitySet)

    # --- Literal tracking (counters + registries persist across functions) ---
    literal_counter: int = 0
    # Every container literal's record by its id (one sequence for lists,
    # dicts and sets); the kind is the record's class.
    container_literals: dict[int, ContainerLiteralInfo] = field(
        default_factory=dict)
    pending_generic_counter: int = 0
    str_var_counter: int = 0
    str_vars: dict[int, ViewVarInfo] = field(default_factory=dict)
    bytes_var_counter: int = 0
    bytes_vars: dict[int, ViewVarInfo] = field(default_factory=dict)
    # Pending numeric locals (tpyc/sema/pending_num.py). The cells are not
    # function state: a trial rolls that back, and a settle made in one
    # must stay made, as the scope it publishes to stays updated.
    pending_num_cells: dict[int, PendingNumCell] = field(default_factory=dict)
    pending_num_counter: int = 0
    # Bumped whenever a cell gains evidence or settles: what a cell's
    # evidence joins to so far is cached against it.
    pending_num_epoch: int = 0
    # How many `trial_scope`s are open. The deferred operations over pending
    # numbers are function state a trial rolls back, so they resolve only
    # outside one: a resolution inside would be replayed after the rollback.
    trial_depth: int = 0
    # The one expression now being analyzed as a consumer a pending number
    # may reach; any other gets the local settled first.
    pending_ok_node: TpyExpr | None = None
    # The one expression now being analyzed as a consumer a list whose
    # element is not decided yet may reach; any other gets the element
    # settled first.
    pending_list_ok_node: TpyExpr | None = None
    # The expressions now being analyzed as truth tests (a condition and
    # the operands it distributes over): a container whose leaves are not
    # decided yet reaches them undecided (its truth is its size).
    truth_ok_node: tuple = ()
    # The leaves of the condition under analysis whose truth test is built
    # at their own analysis step, inside the narrowing their operands
    # apply (`ExpressionAnalyzer.analyze_condition`).
    truth_leaves: tuple = ()
    # Set while `sema.truth` analyzes a test it built: the `bool(x)` leaves
    # of that test are builtin, and build no test of their own.
    truth_building: bool = False
    # Numbers the formals `sema.truth` binds (`__truth_<n>`).
    truth_formal_counter: int = 0
    # Innermost last: the calls under analysis whose arguments are scored
    # or inferred from before a parameter decides them (`OpenCallArgs`).
    open_call_args: list[OpenCallArgs] = field(default_factory=list)

    # --- Test annotation facts (persist across functions) ---
    declared_var_types: dict[tuple[int, str], TpyType] = field(default_factory=dict)
    ptr_deref_facts: dict[tuple[int, str], bool] = field(default_factory=dict)
    subscript_bounds_facts: dict[tuple[int, str], bool] = field(default_factory=dict)
    div_zero_facts: dict[tuple[int, str], bool] = field(default_factory=dict)
    cast_safe_facts: dict[tuple[int, str], bool] = field(default_factory=dict)
    # (def line, func name) -> FunctionInfo, for # tpyc: frame_send/frame_sync.
    # Holds the fi, not the answer -- frame traits resolve lazily because
    # awaited sub-frames may belong to bodies analyzed later.
    frame_fact_fns: dict = field(default_factory=dict)

    # --- Import tracking ---
    imports: dict[str, set[tuple[str, str]] | None | str] = field(default_factory=dict)
    # Source line of each user-module import statement, so a diagnostic about
    # an imported NAME can point at the import instead of the whole file
    # (the name tuples in `imports` carry no location of their own).
    user_module_import_lines: dict[str, int] = field(default_factory=dict)
    bare_module_imports: set[str] = field(default_factory=set)
    imported_names: dict[str, tuple[str, str]] = field(default_factory=dict)

    # --- Cross-module support ---
    module_name: str = "__main__"
    # File-derived module name used by codegen for namespaces. Identical to
    # `module_name` for non-entry modules; for the entry point, codegen uses
    # the file name while `module_name` stays "__main__" for runtime
    # `__name__` semantics. Set alongside `module_name` in `bind_imports`;
    # consumed by `_register_union_wrappers` so the wrapper-index origin
    # matches the comparison codegen does against its own `module_name`.
    cpp_module_name: str = "__main__"
    module_cpp_namespace: str | None = None  # from `__tpy__` "cpp_namespace"
    # The current module's opaque plugin payload (`FrontendModule.macro_data`,
    # `TpyModule.macro_data`). Stashed per-module in `bind_imports` so a
    # `@call_macro` -- which runs during Pass 7 with no module passed to it --
    # can reach it via `CallMacroContext.module_data`. None for parser-produced
    # modules. (Function macros instead receive it as an explicit argument.)
    macro_data: 'Any' = None
    # The current module's source, for a diagnostic that quotes a value as
    # written. Set in `bind_imports`.
    source_lines: 'Sequence[str]' = ()
    # The names the module's own top-level `def`s bind, known before their
    # signatures are registered.
    module_def_names: frozenset[str] = frozenset()
    # Reference to the current module's `CompiledModule.exports`. Set by
    # `Compiler._finalize_declarations` so the registration paths can
    # find pre-populated skeleton RecordInfo / FunctionInfo /
    # ProtocolInfo / enum NominalType objects (created by
    # `_pre_populate_decl_exports`) and mutate them in place rather than
    # allocating new ones. Peer modules' analyzer registries, populated
    # by `bind_imports` via `module_info.{records,functions,...}`,
    # capture references to the same skeletons; in-place mutation lets
    # those peer registries see the freshly-finalized data without a
    # post-hoc resync. None when no pre-populated exports are
    # attached (e.g. ad-hoc analyzer construction in tests / REPL).
    module_decl_exports: 'object | None' = None
    # Reference to the current module's per-module attribute table
    # (aliased from `CompiledModule.module_attributes`). Registration
    # paths install bindings here as they mint/adopt records,
    # functions, protocols, enums, variables, type aliases, and
    # imports. None when no compiler-provided table is attached
    # (ad-hoc analyzer construction in tests / REPL), in which case
    # `install_binding` no-ops.
    module_attributes: 'dict | None' = None
    # The peers still being imported while this module runs at import
    # (`ImportOrder.reader`); None when there are none.
    import_view: 'ReaderView | None' = None
    top_level_decls: dict[str, int] = field(default_factory=dict)
    # The module's statements as the body of its generated `__tpy_init`:
    # sema analyzes them on the function-body path, and the lowering and
    # MIR read this same function.
    module_init_function: 'TpyFunction | None' = None
    # The module-level statement currently being analyzed at depth 0, set by
    # the module's body walk (`_prescan_and_analyze_body`). A binding made by THIS statement is
    # the module's namespace-scope storage; one made inside an `if`/`for`/
    # `try` body at module level is a local of the generated `__tpy_init`,
    # with no slot to export, import or borrow from.
    current_module_stmt: 'TpyStmt | None' = None
    # Defining modules this module's code references. Populated by
    # sema.reach_analysis after analysis completes; consumed by codegen
    # to drive transitive include emission.
    reached: set[str] = field(default_factory=set)

    # --- Owning-slot copy verdicts (sema/own_copy.py) ---
    # Every obligation this module's bodies recorded, so the ones no
    # instantiation reached can be dropped once the workspace is analyzed.
    own_copy_obligations: list = field(default_factory=list)
    # Instantiations resolved in this module with a fully concrete
    # substitution -- the roots the discharge walks from.
    own_copy_roots: list = field(default_factory=list)
    _own_copy_seen_roots: IdentityMap = field(default_factory=IdentityMap)
    # Generic callees instantiated with a payload that still names a type
    # param. Both this and `own_copy_obligations` are append-only and sliced
    # per body at `own_copy_mark` / `own_copy_drain`, rather than held on
    # `func`: nested-def analysis deep-copies and then discards that state,
    # which would strand a closure's obligations away from the placeholder
    # they hold. The edge instantiating a discarded generator expression's
    # frame is cleared to None in place.
    own_copy_forwards: list = field(default_factory=list)
    # The spans of both lists a genexpr's function filled while it was analyzed
    # in the middle of an enclosing body: that function drained them already,
    # so the enclosing body's drain leaves them out.
    own_copy_inner_spans: list = field(default_factory=list)
    # Per body collecting them, the type parameters already recorded as a
    # composite leaf (`note_composite_leaves`): the first composite names
    # the refusal.
    composite_leaves_noted: 'IdentityMap[TpyFunction, set[str]]' = field(
        default_factory=IdentityMap)

    # Top-level names whose module slot an annotation declares: a typed
    # global `register_globals` put in `global_scope` before any statement
    # was analyzed, a holed one once its statement fills it, a whole `_`
    # once its init is analyzed (stored as the unannotated global is). A
    # function's `global` write converts to such a slot's type. Distinct
    # from the scope's membership, which also carries inferred top-level
    # bindings once their init has been analyzed.
    annotated_globals: set[str] = field(default_factory=set)

    # Module globals some function in this module rebinds through `global`,
    # mapped to that function's name (`global_write_facts`); read through
    # `rebound_globals`. Decided once, over the expanded bodies, before any
    # body is analyzed, because a borrow return in the FIRST body has to
    # know about a rebind in the last one.
    _rebound_globals: dict[str, str] | None = None
    # The (constant, head name) pairs `check_head_binding` checked while the
    # declared constants were typed, before `_rebound_globals` is known:
    # their rebind leg runs once it is (`check_constant_heads_not_rebound`);
    # None after, when a constant in a block of module statements is checked
    # at once.
    # Each entry carries the refusal's `prefix` and `runs` wording.
    _heads_to_check_for_rebind: (
        'list[tuple[ConstantReads, str, str, str]] | None') = field(
            default_factory=list)

    # Whether a generator expression sits in a body that may be emitted in a
    # header (`module_has_header_genexpr`), so the module emits
    # `<mod>_inl.hpp`; read through `header_genexpr`. Set once, over the
    # expanded bodies.
    _header_genexpr: bool | None = None

    # --- Final globals ---
    final_globals: set[str] = field(default_factory=set)
    # The names the module's statements bind, nested defs aside: a constant
    # initializer reading one that is not bound yet reads no constant.
    module_bound_names: frozenset[str] = frozenset()
    # The module's one minter of compiler-introduced names (`name_alloc`),
    # and its call-macro expander (`call_expander`), once created.
    name_allocator: Any = None
    call_expander: Any = None
    # What the module's top-level statements bind as written, in source
    # order (`written_bindings`): the binding a constant initializer's head
    # name holds when it runs. Set by `bind_imports`, before any reader.
    module_bindings: ModuleBindings | None = None
    # The module's Final globals whose initializer is not a C++ constant
    # expression (`final_is_runtime`): codegen defines them `const`, not
    # `constexpr`, a Final reading one is runtime too, and the module's
    # export carries it (`ModuleVarInfo.runtime_final`). A class constant's
    # fact is on its record (`RecordInfo.runtime_class_constants`).
    runtime_finals: set[str] = field(default_factory=set)
    # The checks `when_declarations_settled` queues until
    # `SemanticAnalyzer.close_prerequisites` runs them.
    settled_checks: list[Callable[[], None]] = field(default_factory=list)
    # Each judged default's analyzed twin, stored with the slot it fills
    # (`DefaultJudge.land_param` and its siblings); the render reads it by
    # its slot.
    default_landings: DefaultLandings = field(default_factory=DefaultLandings)
    # Generic class types formed before their field defaults were judged,
    # checked once they are (`TypeOperations.check_pending_default_forms`).
    pending_default_forms: list[
        tuple[TpyType, RecordInfo, 'SourceLocation | None']] = field(
            default_factory=list)

    # --- Builtins ---
    builtin_names: dict[str, TpyType] = field(default_factory=dict)

    # --- Namespace hierarchy (global/builtins persist) ---
    builtins_ns: Namespace | None = None
    macro_ns: Namespace | None = None
    global_ns: Namespace | None = None

    # --- Macro dep modules (populated after macros run) ---
    macro_dep_modules: set[str] = field(default_factory=set)

    # --- Recursive union aliases (self-referencing) ---
    recursive_union_names: set[str] = field(default_factory=set)

    # --- Module resolver (parser-owned) ---
    # The `TypeResolver` the parser built for this module.  Wired by
    # `sema.analyzer.analyze()` from `module.resolver`.  Consumed by:
    #   - `_infer_field_type_from_default` to look up same-module
    #     records via the parser's registry (not yet in `ctx.registry`
    #     when the field-default pass runs).
    #   - `register_record`'s macro post-resolve step (resolves
    #     TypeRefNodes in bodies of methods added by class macros,
    #     which join the record after the module-level `resolve_refs`
    #     walk has already finished).
    # No other sema code should touch this; the main parser ->
    # TpyType binding happens via `parse.resolve_refs.resolve_refs`.
    parser_resolver: 'TypeResolver | None' = None

    # --- Control flow (persistent) ---
    in_comprehension: int = 0
    # Nesting depth of CONDITIONALLY EVALUATED operands (a logical RHS, a
    # ternary arm, a chained comparator past the first). An argument built
    # there runs only when the branch is taken -- except where the value
    # cannot move and so cannot be deferred into the branch, which
    # `warn_cond_operand_eager_arg` reports. Zeroed for the duration of a
    # body that carries its own region (`ScopeTracker.deferred_body`).
    cond_operand_depth: int = 0
    # REPL mode: allow @error_return calls at top level (unwrap with panic)
    allow_top_level_error_unwrap: bool = False
    # Re-entry guard for `is_type_nocopy` on a `RecursiveAliasInstanceType`:
    # the wrapper's own self-reference (`list[Tree[T]]` member) would otherwise
    # recurse into Tree[T] forever. Conservative False at the recursion point
    # mirrors `RecursiveAliasInstanceType.is_value_type`'s guard in typesys.
    _evaluating_alias_nocopy: set = field(default_factory=set)
    # Re-entry guard for `is_type_non_copyable`'s record-field walk: a
    # self-/mutually-referential record (`children: list[Node]`) would recurse
    # forever. Conservative False at the recursion point, mirroring the alias
    # guard above. is_type_nocopy needs no such set -- it walks type args only.
    _evaluating_record_noncopyable: set = field(default_factory=set)

    # --- Last-use tracking (shared with codegen, persists across functions) ---
    all_last_uses: IdentitySet = field(default_factory=IdentitySet)
    # Per name read, the leaves (element paths, `()` the value whole) its
    # type holds readonly, which no transfer of the read gives away
    # (`TypeCompatibility.read_gives`); a read keeping none is absent.
    read_keeps: IdentityMap = field(default_factory=IdentityMap)
    # Per `del` statement, the names it only unbinds: their read there
    # keeps a leaf (`read_keeps`), so no sink takes their object.
    del_keeps: IdentityMap = field(default_factory=IdentityMap)
    # The committed arguments of the `OPEN_SAME_T` slot class
    # (`TypeCompatibility.note_open_same_t_arg`): a read of a body's own
    # open `T` at a callee parameter of that `T`.
    open_same_t_args: IdentitySet = field(default_factory=IdentitySet)
    # Last-use reads whose active alias is read in the same statement (any
    # order), with those aliases: a by-VALUE owning slot moves the name while
    # binding, which C++ may sequence before the alias read, so such a slot
    # copies instead; a reference slot copies where an alias still refers
    # into the object (`move_before_alias_reads`).
    same_stmt_alias_reads: IdentityMap = field(default_factory=IdentityMap)
    # Name reads that may run more than once on one binding of the name (a
    # comprehension's per-item part, a lambda body, a loop body or `while`
    # condition the name is live around; `liveness._Walk.repeated_reads`):
    # never a last use, and never a consuming read.
    repeated_reads: IdentitySet = field(default_factory=IdentitySet)
    # Name reads a statement reads more than once, each as the object of a
    # field read, not live after it
    # (`liveness._Walk.distinct_field_reads`), with those fields.
    distinct_field_reads: IdentityMap = field(default_factory=IdentityMap)
    # The per-leaf ownership record of every source an owning sink checked
    # (`source_records.SourceRecord`), keyed by the peeled source node and
    # read through `source_records.read_record` / `verdict`.
    source_records: IdentityMap = field(default_factory=IdentityMap)
    # The union member a value landed in, by its receiving boundary
    # (`landings`: holder -> {role: {path: member}}), published by each
    # settled body and by the defaults' commit; the lowering reads it.
    union_landings: PublishedLandings = field(default_factory=PublishedLandings)
    # What each place that takes ownership does with the parts it is given
    # (`takings`: holder -> {role: Taking}), from every settled body, the
    # defaults' commit and the checks run after a body settled; published as
    # `TpyModule.takings`.
    module_takings: IdentityMap = field(default_factory=IdentityMap)
    # Each literal's settled type by boundary (`settled`), and the settled
    # type of each read typed by a literal or a pending type; published as
    # `TpyModule.settled_types`.
    module_settled: IdentityMap = field(default_factory=IdentityMap)
    # Each copy a call filled for a default -> each written node with its
    # copy; the ones `filled_defaults` holds are the committed calls'.
    default_fills: IdentityMap = field(default_factory=IdentityMap)
    # Of them, the places in a nested def whose slot is a container of the
    # enclosing body, which settles after it (`_finalize_taking_slots`).
    open_taking_slots: list[Any] = field(default_factory=list)
    # Under the test harness, every boundary `takings.take` was asked about,
    # with the source it was asked for (`taking_presence`).
    asked_takings: 'IdentityMap | None' = field(
        default_factory=lambda: IdentityMap() if _ASSERT_SLOT_EFFECTS else None)
    # The place that took each settled source, by its peeled node
    # (`takings.copies_at`).
    taken_at: IdentityMap = field(default_factory=IdentityMap)
    # Every argument a committed call fills from its callee's default
    # (`CallAnalyzer.commit_args`), and the initializer an `@overload`
    # copy binds an omitted parameter to, with each coercion its slot
    # wrapped around it (`publish_filled_value`): it names what the default
    # names where it is written, so the lowering spells its names from the
    # root.
    filled_defaults: IdentitySet = field(default_factory=IdentitySet)
    # Where a default's commit holds its landings and takings instead of
    # publishing them (`default_landings_held`).
    held_default_landings: 'list[HeldDefault] | None' = None
    # Each member of a literal source with a record, by its peeled node:
    # the record's key and the member's path in it
    # (`source_records.read_record`).
    member_sources: IdentityMap = field(default_factory=IdentityMap)
    # The place reads (`place_reads`) whose owning sink moves them out of
    # storage a named root owns (`TypeCompatibility.path_moves`), stamped
    # once when the body settles; the lowering reads this, never the
    # verdict's inputs.
    moved_places: IdentitySet = field(default_factory=IdentitySet)
    # Each place path read an owning sink took (`PlaceRead`, by its peeled
    # node): its root and the per-step facts taken where it is read, which
    # its record's move verdict reads (`TypeCompatibility.path_moves`).
    place_reads: IdentityMap = field(default_factory=IdentityMap)
    # What each binding of the module's bodies owns
    # (`binding_ownership.BindingOwnership`), written once per body when its
    # owning reads settle: per function node its LOCAL entries
    # (`BodyOwnership`), per binding site node (a for statement, a
    # loop-head unpack, a comprehension clause, a with item, an except
    # handler, a match case) its targets' entries.
    body_ownership: IdentityMap = field(default_factory=IdentityMap)
    site_ownership: IdentityMap = field(default_factory=IdentityMap)
    # What each name binding of the module's bodies puts in the name's
    # storage (`alias_rebind.BindKind`), by its site node (a declaration, an
    # assignment, a walrus): the function's `bind_kinds`, kept past its
    # body's sema state for the lowering (`binding_ownership.site_bind_kind`).
    site_bind_kinds: IdentityMap = field(default_factory=IdentityMap)
    # The declarations that bind a call's `val_or_ref_t` result itself
    # (`binding_ownership.binds_val_or_ref`), decided once at settlement.
    val_or_ref_decls: IdentitySet = field(default_factory=IdentitySet)
    # The resumable frame locals declared off such a call (their one
    # binding): the frame field holds the call's `val_or_ref_t` result, a
    # reference at a reference instantiation. Keyed by the frame's function.
    val_or_ref_frame_locals: IdentityMap = field(default_factory=IdentityMap)
    # Every name read's binding identity (`read_binding.ReadBinding`),
    # recorded where the read is analyzed.
    read_bindings: IdentityMap = field(default_factory=IdentityMap)
    # The reads of a `Final` -- a name, a module's variable, a class's
    # constant -- decided where the read resolves (`note_final_read`).
    final_reads: IdentitySet = field(default_factory=IdentitySet)
    # The reads a statement reads again after the owning slot takes them
    # (an augmented subscript's key, which its getter reads too): no owning
    # slot moves them (`compatibility.records_slot`).
    reread_reads: IdentitySet = field(default_factory=IdentitySet)
    # The closure-capture warnings emitted, by source position and text
    # (`capture_copies.warn_once`).
    capture_warnings: set[tuple[int, int, str]] = field(default_factory=set)
    # The comprehension variable reads their clause moves
    # (`TypeCompatibility.comp_elem_moves`), each with how it decided
    # (`binding_ownership.CompMove`): the source record and the lowering
    # both read it.
    comp_moves: IdentityMap = field(default_factory=IdentityMap)
    # The comprehension clauses whose consumption waits for their element
    # (`CompCandidate`), by clause.
    comp_candidates: IdentityMap = field(default_factory=IdentityMap)
    # Name reads that resolve to a comprehension's own variable, mapped to
    # the clause binding it (`CompTarget`): an owning sink's verdict on one
    # is its clause's, never the function's name-keyed ownership fact,
    # which speaks for an enclosing binding of the name.
    comp_var_reads: IdentityMap = field(default_factory=IdentityMap)
    # The `return <name>` values under a non-suspending finally
    # (liveness.collect_finally_return_candidates; every such return -- the
    # finally can reach the local through aliases/closures, so candidacy is
    # structural, not read-based). Return analysis re-marks eligible
    # reference-type shapes as last-use and stamps
    # TpyReturn.finally_deferred_capture (codegen then materializes the
    # return value after the inline finally chain).
    finally_return_candidates: IdentitySet = field(default_factory=IdentitySet)
    # The returned name members a finally REBINDS: they keep the eager
    # capture, a copy, which a non-copyable type cannot take.
    finally_rebound_returns: IdentitySet = field(default_factory=IdentitySet)

    # Per-function states of the generators whose yield rooting checks
    # (`pending_yield_root_checks`) are still owed. The checks read
    # `return_borrows_from` of the callees behind the yields, filled at the
    # END of each callee's body analysis -- so a check run during the
    # generator's own body would answer differently depending on whether
    # the callee sits above or below it. The whole state is kept (not a
    # copy) because the check asks this function's params, scope and frame
    # locals; the scope and namespace ride in the record rather than on the
    # state, which the body-exit path nulls.
    deferred_yield_root_checks: list['ParkedFunctionState'] = field(default_factory=list)
    # The `with` targets read after their statement (`enclose_head_roots`),
    # each with its value and type, answered once every callee's borrow
    # fact is final: a module-level `with` is analyzed before the bodies of
    # the methods it calls.
    deferred_head_enclosures: list[tuple['ParkedFunctionState', 'TpyExpr', 'TpyType | None']] = field(default_factory=list)
    # Scope escapes whose diagnostic waits for a callee's borrow fact
    # (`ScopeTracker.settle_deferred_escapes`).
    deferred_escapes: list['DeferredEscape'] = field(default_factory=list)
    # Per loop statement: the names a pass of it binds
    # (`prescan.LoopBindings`), walked once per outermost loop and shared
    # with the frame layout.
    loop_bindings: IdentityMap = field(default_factory=IdentityMap)
    # Per statement list: its `prescan.BlockSummary`, built once by the
    # body's pre-scan and shared by every write view over it. Not on
    # the function state, which `save_function_state` deep-copies.
    write_summaries: IdentityMap = field(default_factory=IdentityMap)
    # This module's generator and async functions, whose close fact is
    # decided once every body is analyzed (sema/frame_close.py).
    frame_close_fis: list[FunctionInfo] = field(default_factory=list)
    # Checks that read a record trait (nocopy / Send / Sync) queued while
    # the records they may name are not yet solved (sema/record_traits.py);
    # None when a check runs at once.
    after_types_checks: 'list[Callable[[], None]] | None' = None
    # The last analyzer phase this module completed (`PHASE_*`; the
    # analyzer's phase-counter guard advances it).
    completed_phase: int = 0
    # The builder expansion's records registered after the `types` seal,
    # solved together when the group closes (`TypeRegistrar.late_group`).
    late_group: 'LateGroup | None' = None
    # Loop binding constness, decided once the component's mutation facts
    # are final (`resolve_loop_bindings`): every loop / comprehension clause
    # binding with whether it may bind const at all, the bindings a body
    # writes directly, and the call edges whose callee may write through a
    # binding (`MutationCallEdge.bindings`). Kept off the function state,
    # whose snapshot a nested def discards, and off `call_edges`, which
    # Phase 2 clears.
    loop_binders: list[tuple[object, bool]] = field(default_factory=list)
    # Per loop / comprehension binding site (`Scope.binders`), what its
    # element comes out of (`LoopSources`): keyed by the site, so a nested
    # def writing an enclosing loop's variable climbs it too. One loop var
    # can borrow MANY sources: a `*args` pack is a single argument slot
    # holding many operands, so an iterable borrowing the pack borrows every
    # one of them.
    loop_var_iterable: IdentityMap = field(default_factory=IdentityMap)
    binding_writes: list[object] = field(default_factory=list)
    binding_edges: list[MutationCallEdge] = field(default_factory=list)
    # The calls a loop makes while a frame it binds is held across its back
    # edge, decided once mutation facts are final (sema/loop_frames.py).
    pending_loop_frame_calls: list['PendingLoopFrameCall'] = field(
        default_factory=list)
    # Loops whose source a write may reach only through function locals,
    # decided at the end of their body (sema/loop_frames.py).
    pending_source_writes: list['PendingSourceWrite'] = field(
        default_factory=list)
    # Generators bound in a `with` block that live past it, checked against
    # what the managers' exits may write once those facts are final.
    pending_with_exit_checks: list['WithExitCheck'] = field(
        default_factory=list)

    # --- Generator-expression functions ---
    # Set by the analyzer: registers and analyzes a genexpr's function at the
    # expression that creates it, under a function state of its own.
    # The function it replaces, one an earlier analysis of the same
    # expression built, is discarded first.
    analyze_genexpr_function: 'Callable[..., None] | None' = None
    # Installed by the analyzer: promotes a loop-bound local read after its
    # loop (`ExpressionAnalyzer._promote_pending_loop_var`), True when it
    # did -- the one way `resolve_name` answers a `Blocked` read.
    promote_pending_loop_var: 'Callable[[str, object], bool] | None' = None
    # Installed by the analyzer: whether a name read's binding owns its
    # storage (`TypeCompatibility.read_owns_storage`), which the
    # value-category verdicts asked of this context read.
    read_owns_storage: 'Callable[[TpyName], bool] | None' = None
    # Installed by the analyzer: a type as a diagnostic names it
    # (`TypeCompatibility.diag_type`).
    diag_type: 'Callable[[TpyType], TpyType] | None' = None
    # Installed by the analyzer: whether a read may hand its object on as
    # far as its access goes (`TypeCompatibility.read_gives`).
    read_gives: 'Callable[..., bool] | None' = None
    # Installed by the analyzer: the type a unary operator gives on an
    # operand type (`OperatorResolver.unaryop_result`), for a constant
    # typed without the analyzer (`literal_utils.const_expr_type`).
    unaryop_result: 'Callable[[TpyType, str], TpyType | None] | None' = None
    # Installed by the analyzer: the records of the settled body's
    # operations (`OperationRecorder.write_records`).
    write_operation_records: 'Callable[[], None] | None' = None
    # Installed by the analyzer: a type resolved from a written annotation
    # after the module's annotations were finalized, finalized as they were
    # (imported aliases expanded, generic recursive aliases minted).
    finalize_written_type: 'Callable[[TpyType], TpyType] | None' = None
    # The analyzer's protocol checker: the declared-step fact lives there,
    # and the loan reader needs it without an analyzer in hand.
    protocols: 'ProtocolChecker | None' = None
    genexpr_counter: int = 0
    # genexpr function -> the function or method whose emitted body creates
    # its frame (through any nested def or genexpr between them); None at
    # module level. A table, not a node field: a pointer from the function
    # back up to its creator would make the parse tree cyclic.
    genexpr_roots: 'IdentityMap[TpyFunction, TpyFunction | None]' = field(
        default_factory=IdentityMap)
    # The names each function body binds (`local_names_for`), computed once.
    function_local_names: 'IdentityMap[TpyFunction, dict]' = field(
        default_factory=IdentityMap)
    # The lexical positions of each function body's statements and nested
    # defs (`def_reach.DefReach`), computed once.
    def_reach_cache: IdentityMap = field(default_factory=IdentityMap)
    # Per outermost body, the generator expressions created in it, in
    # creation order (`GenexprCreation`); `finalize_pointer_tuples` takes
    # them with the body's final sets.
    genexpr_creators: 'IdentityMap[TpyFunction, list[GenexprCreation]]' = field(
        default_factory=IdentityMap)
    # Bodies of the `for` statements whose iterable is being analyzed: a
    # genexpr created there is pulled once per iteration, so those bodies run
    # between its pulls.
    for_head_bodies: 'list[list[TpyStmt]]' = field(default_factory=list)
    # The operands being analyzed whose consumer decides the receiver credit
    # of a handle-lending call written there (`HandleConsumer`).
    handle_consumers: 'list[HandleConsumer]' = field(default_factory=list)
    # The consumers of operands analyzed before their consumer resolved (an
    # overloaded call's probed arguments), settled when it does.
    awaiting_consumers: 'IdentityMap[TpyExpr, HandleConsumer]' = field(
        default_factory=IdentityMap)
    # The genexprs created while the current statement is analyzed, each with
    # the captures whose narrowing it took: a statement that KEEPS a lazy value
    # (binds it to a name) lets the genexpr outlive it, which the statement
    # checks once its bound type is known.
    stmt_genexprs: 'list[tuple[TpyGeneratorExpression, tuple[str, ...]]]' = field(default_factory=list)
    # The module's top-level statements while they are analyzed: the body a
    # module-level statement's rebind scan looks through.
    module_top_level_stmts: 'list[TpyStmt] | None' = None

    # --- Consuming method tracking ---
    in_consuming_method: bool = False

    # --- Expression type hint ---
    # The hint the current expression is analyzed under, with which of its
    # positions an inferred local decides; set only via `slot_hint_scope`,
    # read through `expr_slot_hint` or `slot_hint_at`.
    current_slot_hint: 'SlotHint | None' = None
    # The expressions whose analysis consulted the slot they are analyzed
    # for -- read its hint, or found none and took what an absent hint
    # gives -- each with the expressions holding it up to a call's argument
    # (`ExpressionAnalyzer.read_slot`).
    slot_reads: IdentitySet = field(default_factory=IdentitySet)
    # The whole value of the unannotated first binding `name = ...` being
    # analysed: a diagnostic on exactly this node can offer annotating the
    # name, which an already-declared name or any other value cannot take.
    name_initializer: 'TpyExpr | None' = None

    # --- Branch-declared variable tracking ---
    # Per analyzed body, its placement table, sealed when stored
    # (`SemanticAnalyzer._store_analysis_results`).
    function_placements: IdentityMap = field(default_factory=IdentityMap)
    # Per statement: the codegen-relevant narrowing facts (same filter as
    # an `if`'s branch facts) that hold after it and did not hold before
    # it -- what the rest of its list may assume.
    post_stmt_facts: IdentityMap = field(default_factory=IdentityMap)
    # Per branching statement, the names first bound inside it that it did
    # NOT hoist: their storage is the block's. A loop-body local hoisted to
    # that statement must not take them for outer storage.
    block_locals_of: IdentityMap = field(default_factory=IdentityMap)

    # --- Extern symbol tracking ---
    extern_symbols: dict[str, str] = field(default_factory=dict)

    # --- Builder-trace fresh-name counters ---
    # hint -> next index. Shared across BuilderTraceExpander instances
    # so two functions that each open an ArgumentParser trace don't
    # both mint __tpy_builder_argparse_args_1, which would collide as
    # a top-level record/function name in the synthesized module.
    builder_trace_fresh_counters: dict[str, int] = field(default_factory=dict)

    # The deferred checks of a lambda's borrow result
    # (`LambdaResultCheck`): whether the borrow roots in a temporary the
    # body creates reads callee borrow facts, which are complete only in
    # the workspace-wide finalize pass.
    # Rolled back by `trial_scope`, so a candidate trial queues nothing.
    pending_lambda_borrow_checks: list[LambdaResultCheck] = field(
        default_factory=list)
    # Closures handed to a `Sync[...]` slot: whether the body writes a
    # capture it holds by value -- its own copy, which concurrent calls
    # would share -- reads callee write facts, final only in the finalize
    # pass. Rolled back by `trial_scope` like the lambda checks above.
    pending_closure_sync_checks: list['TpyExpr'] = field(
        default_factory=list)
    # A nested def's FunctionInfo, or a lambda node -> what its body
    # writes (`ClosureWrites`): neither gets mutation facts of its own, and
    # its callees' facts are final only after the body is analyzed.
    nested_def_writes: IdentityMap = field(default_factory=IdentityMap)
    # The write record of each lambda whose body is being analyzed,
    # innermost last (`LambdaWrites`).
    lambda_writes: list[LambdaWrites] = field(default_factory=list)

    # --- Diagnostics ---
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def is_readonly_name(self, name: str) -> bool:
        """Check if a variable has readonly provenance in its declared scope type.

        isinstance narrowing updates narrowed_types (not scope bindings), so the
        scope binding preserves ReadonlyType even when the expr type is narrowed
        to a concrete member. Reassignment updates the scope binding, so a
        non-readonly reassignment correctly clears this.
        """
        if self.func.current_scope is None:
            return False
        declared = self.func.current_scope.bound_type(name)
        return declared is not None and isinstance(declared, ReadonlyType)

    def class_record_of(self, binding: NameBinding) -> RecordInfo | None:
        """The record a name binding denotes as a class: its own class
        binding -- `cls` included -- or an import (a builtin included) that
        resolves to a record."""
        if binding.kind == BindingKind.RECORD:
            # Authoritative: `cls` names its record, and get_record's
            # short-name key collides for same-named records across modules.
            return binding.record_info
        if (binding.kind == BindingKind.IMPORTED_NAME
                and binding.import_source is not None):
            module, original = binding.import_source
            return self.registry.find_record_by_qname(f"{module}.{original}")
        return None

    def class_of_binding(self, binding: NameBinding) -> RecordInfo | None:
        """The class a callee bound to `binding` constructs, at its
        definition: an import is followed through re-exports
        (`from helpers import list` names `builtins.list`), so two bindings
        of one class compare equal by identity."""
        ref = self.type_ref_bound_path(binding, [binding.name])
        return (ref.info if ref is not None and ref.kind == SymbolKind.RECORD
                else None)

    def functions_of_binding(self, binding: NameBinding
                             ) -> 'list[FunctionInfo] | None':
        """The overloads of the function a callee bound to `binding`
        calls: a `def`'s, or an import's of a function; None for any other
        binding."""
        if binding.kind == BindingKind.FUNCTION:
            return binding.func_infos
        if (binding.kind == BindingKind.IMPORTED_NAME
                and binding.import_source is not None):
            module, original = binding.import_source
            info = self.registry.get_module(module)
            if info is not None and info.functions.get(original):
                return info.functions[original]
        return None

    def factory_of_binding(self, binding: NameBinding) -> TypeDef | None:
        """The generic type factory a constructor callee bound to `binding`
        builds through (`list()` -> `builtins.list`), the class taken at
        its definition (`class_of_binding`); None for a class without one,
        a user class included -- nested or of this module."""
        record = self.class_of_binding(binding)
        td = get_type_def(record.qualified_name()) if record is not None else None
        return td if td is not None and td.type_factory is not None else None

    def get_module(self, module_name: str) -> object | None:
        """The attribute-table holder `resolve_type_path` walks: this
        module's own table (a module never finds its own ModuleInfo while it
        is analyzed), else the registered module's."""
        if module_name == self.module_name:
            return self
        return self.registry.get_module(module_name)

    def _scope_ns(self) -> Namespace | None:
        """The lexical scope names resolve in: the body being analyzed, else
        the module (declarations resolve where they are defined)."""
        return self.func.current_ns or self.global_ns

    def _scope_binding(self, name: str) -> 'NameBinding | Blocked | None':
        """What the head `name` of a module or type path binds; a read a
        constant initializer makes (`check_constant_read`)."""
        ns = self._scope_ns()
        if ns is None:
            return None
        found, owner = ns.lookup_owned(name)
        reads = self.func.constant_reads
        if reads is not None and not isinstance(found, Blocked):
            self.check_constant_read(reads, name, found, owner, None)
        return found

    def _module_of_path(self, root: str, segments: 'list[str]') -> str | None:
        """The module `root.segments...` names: a name bound to an imported
        module (`m`, an alias `mm`), or a dotted chain whose root is unbound
        or a module (`pkg.sub.mod`). None when the root is bound to
        anything but a module -- a local, parameter or class of that name
        shadows the module."""
        return self.module_of_bound_path(self._scope_binding(root), root,
                                         segments)

    def module_of_bound_path(self, binding: 'NameBinding | Blocked | None',
                             root: str, segments: 'list[str]') -> str | None:
        """`_module_of_path` with `binding`, what `root` binds in the scope
        the caller resolves it in, already looked up. A local of the
        function (`Blocked`) names no module."""
        if isinstance(binding, Blocked):
            return None
        if binding is not None and binding.kind != BindingKind.MODULE:
            return None
        if not segments:
            if binding is None:
                return None
            return binding.import_source[0] if binding.import_source else root
        # A dotted chain spells the module from its root name: `import
        # pkg.sub` binds `pkg` to the submodule it imported.
        dotted = ".".join((root, *segments))
        return dotted if self.registry.get_module(dotted) is not None else None

    def warn_import_time_read(self, binding: 'NameBinding | Blocked | None',
                              path: 'list[str]',
                              loc: 'SourceLocation | None') -> None:
        """Warn when CPython cannot evaluate the dotted read `path` at
        import: its head (`binding`, what `path[0]` binds where it is
        read) is a module, and a module along it is still being imported
        (`ImportOrder`). For a read every CPython evaluates when the module
        runs -- a default, a decorator."""
        if self.import_view is None or isinstance(binding, Blocked):
            return
        if binding is not None and binding.kind != BindingKind.MODULE:
            return
        start = (binding.import_source[0]
                 if binding is not None and binding.import_source else path[0])
        self.import_view.read(start, list(path[1:]), EvalKind.EAGER, loc)

    def _final_referent(self, ref: TpyExpr,
                        binding: 'NameBinding | None | object' = _LOOKUP,
                        *, read: bool = False,
                        ) -> 'tuple[object, Fact[object] | None] | None':
        """THE decider of whether analyzed read `ref` reads a `Final` -- a
        value that cannot change while the program runs past the read: the
        declaration holding its folded value and that value's fact (None
        for an enum member), or None when it reads no Final. A name
        resolves where it is read (`binding` when the read resolved it, a
        class body's constant before a module's). `read`: the snapshot
        question (`note_final_read`) -- a module's own Final whose name an
        import binds too is the Final only at a module-level read after the
        declaration; before it the read reads the import, which a call can
        rebind."""
        if isinstance(ref, TpyName):
            if binding is _LOOKUP:
                ns = self.func.current_ns or self.global_ns
                binding = ns.lookup(ref.name)
            if not isinstance(binding, NameBinding) or binding.kind != BindingKind.VARIABLE:
                return None
            if binding.import_source is not None:
                var = self.registry.module_variable(*binding.import_source)
                return ((var, ModuleVarInfo.final_value)
                        if var is not None and var.is_final else None)
            return self._final_decl(binding, ref if read else None)
        if not isinstance(ref, TpyFieldAccess):
            return None
        if ref.enum_member_of is not None:
            return None, None
        owner = ref.class_constant_owner
        if owner is not None:
            if not owner.is_final_class_constant(ref.field):
                return None
            return owner.class_constants.get(ref.field), FieldInfo.constant_value
        if ref.module_var_access is not None:
            module, name = ref.module_var_access
        else:
            module, name = self.module_named_by(ref.obj), ref.field
            if module is None:
                return None
        if module == self.cpp_module_name:
            return self._final_decl(self.global_ns.lookup(name),
                                    ref if read else None)
        var = self.registry.module_variable(module, name)
        return ((var, ModuleVarInfo.final_value)
                if var is not None and var.is_final else None)

    def _final_decl(self, binding: 'NameBinding | None',
                    read: 'TpyExpr | None' = None,
                    ) -> 'tuple[object, Fact[object] | None] | None':
        """`_final_referent` of a binding this module declares, asked of
        snapshot read `read`."""
        decl = binding.constant if binding is not None else None
        if decl is None or decl.kind is not ConstantKind.FINAL:
            return None
        if (read is not None and binding.name in self.imported_names
                and self.global_ns.lookup(binding.name) is binding
                and not (self.is_top_level and read.loc is not None
                         and decl.loc is not None
                         and read.loc.line > decl.loc.line)):
            return None
        return decl, ConstantDecl.folded_value

    def note_final_read(self, read: TpyExpr,
                        binding: 'NameBinding | None | object' = _LOOKUP,
                        ) -> None:
        """Record whether analyzed read `read` reads a `Final`
        (`final_reads`), as `_final_referent` decides it; `binding` is what
        a name read resolved to."""
        if self._final_referent(read, binding, read=True) is not None:
            self.final_reads.add(read)
        else:
            self.final_reads.discard(read)

    def constant_ref_value(self, ref: TpyExpr) -> tuple[bool, object]:
        """Whether analyzed node `ref` reads a compile-time constant -- an
        enum member, a `Final` class constant, a module `Final`
        (`_final_referent`) -- and the constant's folded value
        (`ConstantDecl.folded_value`, `FieldInfo.constant_value`,
        `ModuleVarInfo.final_value`); NO_VALUE when it has none (a runtime
        Final, an import-cycle peer's, an enum member)."""
        found = self._final_referent(ref)
        if found is None:
            return False, NO_VALUE
        holder, value_fact = found
        if holder is None or value_fact is None:
            return True, NO_VALUE
        return True, _published(holder, value_fact)

    def module_named_by(self, expr: TpyExpr) -> str | None:
        """The module an expression names (`m`, `mm`, `pkg.sub.mod`), or
        None. The head step of every module-qualified call and type path."""
        path = name_path(expr)
        return self._module_of_path(path[0], path[1:]) if path else None

    def type_ref(self, expr: TpyExpr, member: str | None = None) -> SymbolBinding | None:
        """The class or enum `expr` names -- `expr.member` when `member` is
        given -- or None. The head is a class / enum binding (local,
        from-imported, `cls`) or the longest prefix naming a module (`m`,
        `mm`, `pkg.sub.mod`); every further segment is a type nested in what
        the previous one reached (`resolve_type_path`). A local or
        parameter named like the head shadows it."""
        path = name_path(expr)
        if path is None:
            return None
        if member is not None:
            path.append(member)
        head = expr
        while isinstance(head, TpyFieldAccess):
            head = head.obj
        if is_bound_callee(head):
            # A filled default's class, named by its binding wherever it
            # stands (`class_callee`).
            return self.type_ref_bound_path(head.default_referent.ctor, path)
        return self.type_ref_path(path)

    def class_ref(self, expr: TpyExpr) -> SymbolBinding | None:
        """The class or enum `expr` names as one a call constructs (`C`,
        `m.Outer.Inner`), or None. A function, module, protocol, variable
        or type form (`Fn`, `Own`) is not, and neither is `cls` in a
        classmethod: the class as a value, which needs `type[T]`."""
        if isinstance(expr, TpyName):
            ns = self.func.current_ns
            binding = ns.lookup(expr.name) if ns else None
            if (isinstance(binding, NameBinding)
                    and binding.kind == BindingKind.RECORD
                    and binding.is_sema_alias):
                return None
        ref = self.type_ref(expr)
        if ref is None or (ref.kind != SymbolKind.ENUM
                           and ref.info.is_keyword_stub):
            return None
        return ref

    def parent_init_call(
            self, child: RecordInfo, call: TpyMethodCall,
            head: 'Callable[[str], NameBinding | Blocked | None] | None' = None,
    ) -> ParentInitCall | None:
        """Whether `call`, in a constructor of `child`, calls a parent's
        `__init__`: `super().__init__(...)` with `super` binding the builtin
        (also through a walrus, `(s := super()).__init__(...)`, which body
        analysis types as the same call), or `C.__init__(self, ...)` with `C` a class the scope names (`m.C`,
        an import alias). `head` says what a name binds where the call is
        written (by default the scope being analyzed), so the answer is the
        same before the body is analyzed as while it is."""
        if call.method != "__init__":
            return None
        lookup = head or self._scope_binding
        obj = call.obj
        while isinstance(obj, TpyNamedExpr):
            obj = obj.value
        if isinstance(obj, TpyCall):
            if (not isinstance(obj.func, TpyName) or obj.args or obj.kwargs):
                return None
            binding = lookup(obj.func.name)
            if not (isinstance(binding, NameBinding)
                    and binding.kind == BindingKind.IMPORTED_NAME
                    and binding.import_source == ("builtins", "super")):
                return None
            return ParentInitCall(
                self.registry.super_init_direct_base(child), call.args)
        path = name_path(obj)
        if path is None:
            return None
        ref = self.type_ref_bound_path(lookup(path[0]), path)
        if ref is None or ref.kind != SymbolKind.RECORD:
            return None
        return ParentInitCall(
            self.registry.init_direct_base(child, ref.info), call.args[1:])

    def type_ref_path(self, path: 'list[str]') -> SymbolBinding | None:
        """`type_ref` over the names of a dotted path (`["m", "Outer",
        "Err"]`), for a position that holds the names rather than an
        expression (an `except` clause)."""
        return self.type_ref_bound_path(self._scope_binding(path[0]), path)

    def type_ref_bound_path(self, binding: 'NameBinding | Blocked | None',
                            path: 'list[str]') -> SymbolBinding | None:
        """`type_ref_path` with `binding`, what the head `path[0]` binds in
        the scope the caller resolves it in, already looked up. A local of
        the function (`Blocked`) names no type."""
        if isinstance(binding, Blocked):
            return None
        root, members = path[0], list(path[1:])
        if binding is None or binding.kind == BindingKind.MODULE:
            for k in range(len(members) - 1, -1, -1):
                module = self.module_of_bound_path(binding, root, members[:k])
                if module is not None:
                    return resolve_type_path(self, module, members[k], members[k + 1:])
            return None
        if binding.kind == BindingKind.ENUM:
            if members:
                return None
            enum_type = binding.enum_type
            return SymbolBinding(
                local_name=root, kind=SymbolKind.ENUM, info=enum_type,
                defining_module=None, canonical_name=enum_type.name)
        record = self.class_record_of(binding)
        if record is None:
            if binding.kind != BindingKind.IMPORTED_NAME or binding.import_source is None:
                return None
            return resolve_type_path(self, *binding.import_source, members)
        if not members:
            return SymbolBinding(
                local_name=root, kind=SymbolKind.RECORD, info=record,
                defining_module=record.defining_module, canonical_name=record.name)
        return resolve_type_path(
            self, record.defining_module or self.module_name, record.name, members)

    def type_path_miss(self, path: 'list[str]', not_a_type: str) -> str | None:
        """Why a dotted path `type_ref_path` did not resolve: the longest
        prefix naming a module or class and the member it lacks, in
        CPython's AttributeError words -- or, when that member exists but
        is no class, that it is not `not_a_type`. None when no prefix
        resolves."""
        for k in range(len(path) - 1, 0, -1):
            prefix, missing = path[:k], path[k]
            spelled = ".".join(prefix)
            owner = self.type_ref_path(prefix)
            if owner is not None:
                if not self.class_has_member(owner, missing):
                    return f"class '{spelled}' has no attribute '{missing}'"
                return f"'{'.'.join(path)}' is not {not_a_type}"
            module = self._module_of_path(prefix[0], prefix[1:])
            if module is not None:
                if walk_attribute_chain(self, module, missing, lambda _b: True) is None:
                    return f"module '{spelled}' has no attribute '{missing}'"
                return f"'{'.'.join(path)}' is not {not_a_type}"
        return None

    def class_has_member(self, owner: SymbolBinding, name: str) -> bool:
        if owner.kind == SymbolKind.ENUM:
            info = enum_info_of(owner.info)
            return info is not None and name in info.members
        return name in self.registry.class_member_names(owner.info)

    def type_pair(self, a: TpyType, b: TpyType) -> tuple[str, str]:
        """`disambiguated_pair` for this module: two types that read alike
        are told apart by module, a class of this module keeping its name."""
        return disambiguated_pair(a, b, self.module_name)

    def type_of_ref(self, ref: SymbolBinding) -> TpyType:
        """The type a class or enum reference names (its instances' type)."""
        if ref.kind == SymbolKind.ENUM:
            return ref.info
        return record_owner(ref.info)

    def _resolve_loc(self, node: TpyExpr | TpyStmt | TpyRecord | None) -> SourceLocation | None:
        """Resolve source location from a node, with fallback to current function/record."""
        loc = getattr(node, 'loc', None) if node else None
        if loc is None and isinstance(self.func.current_function, TpyFunction):
            loc = self.func.current_function.loc
        if loc is None and self.record_ctx.record is not None:
            loc = self.record_ctx.record.loc
        return loc

    def error(self, message: str, node: TpyExpr | TpyStmt | None = None) -> SemanticError:
        """Create a SemanticError with location from a node."""
        return SemanticError(message, self._resolve_loc(node))

    def undeduced_hole_error(self, annotation: TpyType, value: TpyExpr,
                             at: 'TpyExpr | TpyStmt | SourceLocation',
                             spelled: 'SourceLocation | None' = None
                             ) -> SemanticError:
        """The refusal of a declaration annotated `annotation` whose
        `value` leaves one of its holes open (`xs: list[_] = []`), at
        `at`. `spelled` locates the annotation as written, quoted when
        `annotation` holds no hole (an alias dropped each `_`)."""
        text = (value.loc.span_text(self.source_lines)
                if value.loc is not None else None)
        example = replace_holes(
            annotation,
            lambda h: (self.default_int_type
                       if h.kind == TypeParamKind.TYPE else 1))  # type: ignore[arg-type,return-value]
        written = (spelled.span_text(self.source_lines)
                   if spelled is not None and not contains_hole(annotation)
                   else None)
        return self.error_at(
            undeduced_hole_message(written or annotation, text or "its value",
                                   example),
            at)

    def error_at(self, message: str,
                 at: 'TpyExpr | TpyStmt | SourceLocation | None'
                 ) -> SemanticError:
        """`error` at a node, or at a location the caller already has (a
        class constant's, which has no statement)."""
        if isinstance(at, SourceLocation) or at is None:
            return self.error_from_loc(message, at)
        return self.error(message, at)

    def ambiguity_error(self, message: str,
                        node: TpyExpr | TpyStmt | None = None
                        ) -> AmbiguousOverloadError:
        """`error` for an overload tie (`AmbiguousOverloadError`)."""
        return AmbiguousOverloadError(message, self._resolve_loc(node))

    def error_from_loc(self, message: str,
                       loc: 'SourceLocation | None') -> SemanticError:
        """Create a SemanticError from a location the caller already has.

        Keeps `error`'s fallback to the enclosing function / record, so a
        diagnostic raised off a recorded line is never less located than one
        raised off a node."""
        return SemanticError(message, loc if loc is not None
                             else self._resolve_loc(None))

    def reject_resumable_nested_def_escape(
            self, name: str, node: 'TpyExpr | TpyStmt | None') -> None:
        """A nested def in an async def / generator is a member function of
        the resumable frame -- it cannot be returned or handed off as a
        value (the callable would dangle once the frame is gone, and a
        member function has no standalone C++ value form). Call it
        directly. No-op in plain sync functions (lambda form escapes fine).
        """
        func = self.func.current_function
        if not isinstance(func, TpyFunction) or not (func.is_async
                                                     or func.is_generator):
            return
        kind = "an async function" if func.is_async else "a generator"
        raise self.error(
            f"nested function '{name}' defined in {kind} cannot escape or "
            f"be passed as a value (it lives on the coroutine frame); call "
            f"it directly", node)

    def emit_error(self, message: str, node: TpyExpr | TpyStmt | None = None) -> None:
        """Record an error diagnostic without raising (allows continued analysis)."""
        self.diagnostics.append(Diagnostic(DiagnosticLevel.ERROR, message, self._resolve_loc(node)))

    def warning(self, message: str, node: TpyExpr | TpyStmt | TpyRecord | None = None) -> Diagnostic:
        """Record a warning diagnostic (doesn't stop compilation)."""
        diag = Diagnostic(DiagnosticLevel.WARNING, message, self._resolve_loc(node))
        self.diagnostics.append(diag)
        return diag

    def warning_from_loc(self, message: str, loc: 'SourceLocation | None') -> Diagnostic:
        """Record a warning diagnostic from a SourceLocation."""
        # A copy: a macro may edit the location it passed.
        diag = Diagnostic(DiagnosticLevel.WARNING, message, copy(loc))
        self.diagnostics.append(diag)
        return diag

    def copy_warning(self, message: 'str | Callable[[str], str]',
                     at: 'TpyExpr | TpyStmt | SourceLocation | None',
                     source: 'TpyExpr | None',
                     path: 'tuple[int, ...]' = (), *,
                     note: 'Callable[[], str] | None' = None) -> None:
        """Warn of a copy into an owning slot at `at`: the copy of
        `source`'s leaves at `path` (`register_copy`). `message` is the
        text, or builds it from the note on the read's binding (`note`)."""
        self.register_copy(message, at, source, path, note=note)

    def copy_error(self, message: 'str | Callable[[str], str]',
                   at: 'TpyExpr | TpyStmt | SourceLocation | None',
                   source: 'TpyExpr | None',
                   path: 'tuple[int, ...]' = (), *,
                   note: 'Callable[[], str] | None' = None) -> None:
        """The located error of an owning slot's copy of `source`'s leaves
        at `path` whose payload has no copy to make (`register_copy`)."""
        self.register_copy(message, at, source, path,
                           level=DiagnosticLevel.ERROR, note=note)

    def register_copy(self, message: 'str | Callable[[str], str]',
                      at: 'TpyExpr | TpyStmt | SourceLocation | None',
                      source: 'TpyExpr | None',
                      path: 'tuple[int, ...]' = (), *,
                      level: DiagnosticLevel = DiagnosticLevel.WARNING,
                      note: 'Callable[[], str] | None' = None,
                      hedge: 'tuple | None' = None) -> None:
        """An owning sink's copy diagnostic. A body's walk only registers
        its words (`CopyWords`), for settlement to print where the source's
        place copies (`TypeCompatibility.project_copies`); outside a walk
        that holds its copies (a check run after settlement) the same
        answer is asked here, an error raised."""
        text = (message if callable(message)
                else (lambda _note, m=message: m))
        loc = (at if isinstance(at, SourceLocation) or at is None
               else self._resolve_loc(at))
        name = (source.name if isinstance(source, TpyName) else "")
        part = (at_path(self.get_expr_type(source), path)
                if source is not None else None)
        entry = CopyWords(name, at, source, path, level, text, loc, note,
                          hedge, self.diag_type(copied_value_type(part))
                          if part is not None else None)
        if self.func.copies_from is not None:
            self.assert_slot_effect("a copy diagnostic")
            self.func.owning_reads.append(entry)
            return
        if copies_at(self, source, path) is False:
            return
        if level is not DiagnosticLevel.ERROR:
            self.assert_slot_effect("a copy warning")
        diag = self.copy_diagnostic(entry, note() if note is not None
                                    else "")
        if level is DiagnosticLevel.ERROR:
            raise SemanticError(diag.message, loc if loc is not None
                                else self._resolve_loc(None))
        self.diagnostics.append(diag)

    def forget_factory_lambda(self, replaced: TpyLambda) -> None:
        """Drop what the places under `replaced`, a class factory's lambda a
        later walk builds again, took, and what its sinks registered."""
        gone = IdentitySet()

        def visit(node: TpyExpr) -> bool:
            # A default filled in is its declaration's node, not the lambda's.
            if node in self.filled_defaults:
                return False
            gone.add(node)
            if isinstance(node, TpyLambda):
                walk_expr_tree(node.body, visit)
            elif (isinstance(node, (TpyName, TpyFieldAccess))
                  and node.factory_expansion is not None):
                walk_expr_tree(node.factory_expansion, visit)
            return True

        walk_expr_tree(replaced, visit)
        fs = self.func
        for node in gone:
            forget_holder(self, node)
            fs.tuple_sinks.pop(node, None)
            self.taken_at.pop(node, None)
        fs.owning_reads = [r for r in fs.owning_reads
                           if not (isinstance(r, CopyWords)
                                   and peel_value_wrappers(r.source) in gone)]

    def copy_diagnostic(self, entry: 'CopyWords',
                        note: str) -> Diagnostic:
        """The diagnostic of copy `entry` with `note`: in its own words, or,
        where several places keep the value (`takings.kept_by_several`), in
        the one text of such a copy, at the read each place is given: at
        one location the texts of two places would read as one. A hedge's
        obligation is recorded against it."""
        if (entry.level is DiagnosticLevel.WARNING
                and kept_by_several(self, entry.source, entry.path)):
            diag = Diagnostic(entry.level,
                              own_copy.several_owners_message(entry.part),
                              self._resolve_loc(entry.source))
        else:
            diag = Diagnostic(entry.level, entry.text(note), entry.loc)
        if entry.hedge is not None:
            display, target, dest, kind, hint = entry.hedge
            self.add_own_copy_obligation(own_copy.OwnCopyObligation(
                display_type=display, target_type=target, dest=dest,
                kind=kind, hint=hint, diag=diag,
                hands_on=self.hands_on_at_own(entry.source)))
        return diag

    def hands_on_at_own(self, read: object) -> bool:
        """Whether `read` is the last use of a bare `x: T` parameter or of
        a local holding only open `T` results (`BodyOwnership.open_owning`,
        settled with the body): borrowed in sema, it hands its value on
        where `T` is `Own[X]` (`param_consume<T>`), so a copy obligation
        recorded at it is no copy there."""
        if not (isinstance(read, TpyName) and read in self.all_last_uses):
            return False
        binding = self.read_bindings.get(read)
        if binding is not None and binding.kind is ReadKind.LOCAL:
            body = self.body_ownership.get(self.func.current_function)
            return body is not None and read.name in body.open_owning
        return self.open_t_param_read(read)

    def open_t_param_read(self, read: object) -> bool:
        """A read of a parameter of this body declared a bare open type
        parameter (`x: T`)."""
        binding = (self.read_bindings.get(read)
                   if isinstance(read, TpyName) else None)
        if binding is None or binding.kind is not ReadKind.PARAM:
            return False
        ptype = next((t for p, t in binding.node.params
                      if p == binding.name), None)
        ptype = unwrap_ref_type(ptype) if isinstance(ptype, TpyType) else None
        return (type(ptype) is TypeParamRef
                and ptype.kind is TypeParamKind.TYPE)

    def type_param_bound(self, type_param_name: str) -> 'TpyType | None':
        """The declared bound for a type parameter in the current context:
        the innermost type-parameter level binding it -- a local of the
        same name hides no bound -- else, outside every namespace (a class
        being registered), the class's.
        """
        ns = self.func.current_ns
        if ns is None:
            return (self.record_ctx.type_param_bounds or {}).get(
                type_param_name)
        for level in ns.type_param_levels():
            found = level.lookup_local(type_param_name)
            if found is not None:
                assert isinstance(found.type, TypeParamRef)
                return found.type.bound
        return None

    def copy_is_unobservable(self, typ: 'TpyType') -> bool:
        """Whether a `ValueType` bound settles the copy question for `typ`.

        True only when the payload's reference-ness is DERIVED from its type
        params and every one of them carries the bound. A payload that is a
        reference type in its own right -- `list[T]`, `Array[T, N]`, a plain
        `class GContainer[T]` -- copies a struct at every instantiation, so
        no bound on `T` silences it; `reference_source_params` returns None
        for exactly those.

        `T: Copyable` deliberately does NOT silence it either: copyable is
        TPy's default, so that bound only says the instantiation is not
        non-copyable (`@nocopy`, or a record with `__del__`) -- it does not
        say the author meant to copy. Only `copy()` at the site says that.

        Every derived param must carry the bound: `tuple[K, V]` with a
        value-typed `K` and an unbounded `V` still copies a `V`.
        """
        params = own_copy.reference_source_params(typ)
        if not params:
            return False
        return all(is_value_type_bound(self.type_param_bound(name))
                   for name in params)

    def defer_own_copy_verdict(
        self, display: 'TpyType', target: 'TpyType', dest: str,
        node: 'TpyExpr | TpyStmt | None', kind: str = own_copy.KIND_SLOT,
        hint: str = "", *, source: 'TpyExpr | None' = None,
        path: 'tuple[int, ...]' = (),
    ) -> bool:
        """Record an owning-slot copy whose payload is still open.

        Returns False -- the sink answers for itself -- when neither the
        stored value nor the slot names a type parameter. Otherwise the body
        warns at declaration time, so a library author reads the copy
        contract without instantiating anything; the warning stands whatever
        the instantiations turn out to be, and a non-copyable one (`@nocopy`,
        or a record with `__del__`) later answers the obligation with the
        located error, which `apply_own_copy_verdicts` puts in this
        diagnostic's place.

        Returns True without warning under a `T: ValueType` bound, which
        makes the copy unobservable. `copy()` at the site is the other
        silencer, and it is handled before the sink is reached.

        The warning is the copy of `source`'s leaves at `path`, registered
        for settlement (`register_copy`): a hedge, or a plain warning for a
        reference-type head, which copies whatever its arguments are.
        """
        if not (own_copy.type_has_type_param(target)
                or own_copy.type_has_type_param(display)):
            return False
        # Both sides describe the same copy, so silence needs both to agree
        # -- a side with no type params has no bound to consult and abstains.
        open_sides = [t for t in (target, display)
                      if own_copy.type_has_type_param(t)]
        if all(self.copy_is_unobservable(t) for t in open_sides):
            return True
        if own_copy.copy_is_hedged(display, target, kind):
            msg = own_copy.hedge_message(display, dest, kind, hint)
        else:
            # A reference-type head is copied whatever its arguments are.
            head = unwrap_readonly(display)
            msg = own_copy.slot_message(head, head, dest, kind, hint,
                                        non_copyable=False)[1]
        self.register_copy(msg, node, source, path,
                           hedge=(display, target, dest, kind, hint))
        return True

    def apply_own_copy_verdicts(self, verdicts: 'own_copy.OwnCopyVerdicts') -> None:
        """Compose this module's diagnostics from its hedges and the verdicts.

        A hedge some instantiation answered is replaced, at its position, by
        the verdicts in the order they resolved; a hedge settlement did not
        emit has no obligation and so gets nothing. Runs after
        every module's discharge, since the verdicts come from any module
        that instantiated this one's bodies, and before the duplicate
        collapse, so a body analyzed once per clone still collapses to one
        report.
        """
        promoted: IdentityMap = IdentityMap()
        for obligation in self.own_copy_obligations:
            replacement = verdicts.promoted(obligation)
            if replacement:
                promoted[obligation.diag] = replacement
        if not promoted:
            return
        composed: list[Diagnostic] = []
        for diag in self.diagnostics:
            composed.extend(promoted.get(diag, (diag,)))
        self.diagnostics[:] = composed

    def record_own_copy_instantiation(
        self, callee: object, subst: 'dict[str, TpyType | int]',
        is_record: bool = False,
        at: 'TpyExpr | SourceLocation | None' = None,
        sources: tuple = (),
        inline: bool = False,
    ) -> None:
        """Note that `callee` (a FunctionInfo, or a RecordInfo when
        `is_record`) was instantiated under `subst`.

        A substitution that still names a type parameter is the enclosing
        generic body's to forward: it is re-composed when that body is
        itself instantiated. A concrete one is a root the discharge starts
        from. `sources` names what inferred a non-plain `Own[X]` binding
        (`own_copy.binding_sources`); `inline` marks the frame of the body's
        own generator expression (`OwnCopyEdge.inline`). `at` is
        the instantiating call, or the location of a class formation: the
        edge reports there (`own_copy.site_key`).
        """
        if not subst:
            return
        pairs = tuple(
            (name, value) for name, value in subst.items()
            if isinstance(value, TpyType)
        )
        # An integer argument is no part of a copy verdict; the storage
        # writes an instantiation decides read it (`Array[P, N]`).
        extents = tuple(
            (name, value) for name, value in subst.items()
            if isinstance(value, int) and not isinstance(value, bool))
        if not pairs and not extents:
            return
        self.assert_slot_effect("a copy-verdict instantiation root")
        inferred = (at is not None and not is_record
                    and not isinstance(at, SourceLocation)
                    and not getattr(at, "type_args", None))
        loc = (at if isinstance(at, SourceLocation)
               else self._resolve_loc(at) if at is not None else None)
        edge = own_copy.OwnCopyEdge(
            callee, pairs, is_record, loc,
            inferred=inferred, sources=sources if inferred else (),
            site=own_copy.site_key(self.module_name, loc), inline=inline,
            extents=extents)
        if any(own_copy.type_has_type_param(value) for _, value in pairs):
            self.own_copy_forwards.append(replace(edge, of_class=self.class_owns(
                {n for _, v in pairs for n in inner_type_param_names(v)})))
            return
        try:
            # Dedup per callee IDENTITY -- the outer map owns the callee, so
            # a substituted RecordInfo that dies cannot have its address
            # recycled into a false hit (see tpyc/identity_map.py).
            seen = self._own_copy_seen_roots.setdefault(callee, set())
            key = (pairs, extents, is_record, edge.site)
            if key in seen:
                return
            seen.add(key)
        except TypeError:
            # An unhashable type arg cannot be deduped; recording the edge
            # twice only costs a repeated (idempotent) discharge.
            pass
        self.own_copy_roots.append(edge)

    def note_pending_type_args(self, expr: 'TpyExpr') -> None:
        """A call whose inferred type arguments nest a pending view (`T |
        None` at `T` inferred from a `str` local) has them settled with the
        body's other snapshots (`pending_elem_type_fields`); a bare pending
        view is rebound by its own resolution."""
        targs = getattr(expr, "inferred_type_args", None) or ()
        if any(isinstance(t, TpyType) and nests_pending_view(t)
               for t in targs):
            self.func.pending_elem_type_fields.append(
                (expr, "inferred_type_args"))

    def note_pending_type_fields(self, node: object, *attrs: str) -> None:
        """`note_pending_type_args` for type fields of `node`."""
        for attr in attrs:
            t = getattr(node, attr, None)
            if isinstance(t, TpyType) and nests_pending_view(t):
                self.func.pending_elem_type_fields.append((node, attr))

    def note_composite_leaves(self, typ: 'TpyType | None') -> None:
        """Record each type parameter the enclosing generic declares itself
        that `typ` holds as a tuple or Optional / union leaf
        (`own_copy.OwnCompositeLeaf`)."""
        func = self.func.current_function
        if typ is None or not isinstance(func, TpyFunction):
            return
        root = self.func.body_root
        if not isinstance(root, TpyFunction):
            return
        declared = self.body_open_type_params()
        if not declared:
            return
        # A generator expression's function forwards its own.
        collector = func if func.is_genexpr else root
        noted = self.composite_leaves_noted.setdefault(collector, set())
        if noted.issuperset(declared):
            return
        leaves = own_copy.composite_leaves(typ, declared)
        if not leaves:
            return
        display = None
        for param in leaves:
            if param.name in noted:
                continue
            noted.add(param.name)
            if display is None:
                display = resolve_int_literals(own_copy.shown_type(typ),
                                               self.default_int_for_literal)
            owner, of_class = self.open_param_owner({param.name})
            self.add_own_copy_obligation(
                own_copy.OwnCompositeLeaf(param, display, owner,
                                          of_class=of_class))

    def note_opt_trait_slots(self, func: 'TpyFunction') -> None:
        """Record an `own_copy.OptTraitSlot` obligation for each binding
        of body `func` held in a generic `T | None` trait form
        (`generic_opt_trait_type`): its result, every local a binding
        started (`fresh_bindings`), at the storage type each settled to, and
        a generator's yielded value where a ternary lands in it. Called
        once the body's deductions resolve, before its obligations drain; a
        nested def's land in its enclosing body's."""
        root = self.func.body_root
        owner = self._opt_slot_owner(func)
        inside = (f" of nested def '{func.name}'"
                  if func is not root and func.is_nested_def else "")
        loc = getattr(func, "loc", None)
        # A generator expression's frame is validated as a body of its own.
        scope = (loc.line if func is not root and loc is not None
                 and not func.is_genexpr else None)
        slots: list[tuple[TpyType | None, str, 'own_copy.OptTraitKey']] = [
            (func.return_type, f"result{inside}", (None, None, scope))]
        for name, node, bound in [(n, node, bound) for n, sites
                                  in self.func.fresh_bindings.items()
                                  for node, bound in sites]:
            # A declaration's settled type -- a deduction's included -- is
            # stamped on it after the fact; else it is the type it bound.
            t = None
            shown = name
            if isinstance(node, TpyVarDecl):
                t = self.var_types.get(node)
                if t is None and isinstance(node.type, TpyType):
                    t = node.type
                # A parser temporary is named as the target it holds.
                shown = node.stands_for or name
            line = getattr(getattr(node, "loc", None), "line", None)
            t = t if t is not None else bound
            if t is None or isinstance(t, NoneType):
                # A local started as None takes its type from a later
                # binding: the type the body's scope settled it to.
                t = self.func.current_scope.bindings.get(name)
            slots.append((t, f"local '{shown}'{inside}", (name, line, scope)))
        if self.func.yields_ternary:
            # No local can be named `yield`: the key is the yield slot's own.
            slots.append((func.generator_yield_type,
                          f"yielded value{inside}", ("yield", None, scope)))
        seen: set = set()
        self._note_callable_result_slots(func, owner, inside, scope)
        for t, binding, key in slots:
            # A local holding a callable registers its open-result guard
            # as a parameter does.
            if key[0] is not None and isinstance(t, TpyType):
                for slot in own_copy.callable_result_slots(
                        t, binding, owner, key=key):
                    self.add_own_copy_obligation(slot)
            opt = generic_opt_trait_type(t if isinstance(t, TpyType) else None)
            param = open_type_param(opt.inner) if opt is not None else None
            if param is None or key in seen:
                continue
            seen.add(key)
            self.add_own_copy_obligation(
                own_copy.OptTraitSlot(param.name, binding, owner, key=key))

    def _note_callable_result_slots(self, func: 'TpyFunction', owner: str,
                                    inside: str, scope: 'int | None') -> None:
        """Each callable held in a parameter or the result of body `func`
        whose result names a type parameter takes its def twin's open form
        (`own_copy.callable_result_slots`). Registered on the signature, so
        every instantiation -- inferred, explicit, a class's -- is checked
        whether or not the body calls it; a class's fields are checked at
        its formation."""
        typed = [(f"parameter '{name}'", ptype) for name, ptype in func.params]
        typed.append(("returned callable", func.return_type))
        for what, typ in typed:
            if not isinstance(typ, TpyType):
                continue
            for slot in own_copy.callable_result_slots(
                    typ, f"{what}{inside}", owner,
                    key=(f"{what}()", None, scope)):
                self.add_own_copy_obligation(slot)

    def _opt_slot_owner(self, func: 'TpyFunction') -> str:
        """The body an `own_copy.OptTraitSlot` refusal names: `f`, or `C.m`
        for a method."""
        root = self.func.body_root
        root_name = root.name if isinstance(root, TpyFunction) else func.name
        rec = self.record_ctx.record
        return f"{rec.name}.{root_name}" if rec is not None else root_name

    def _open_opt_slot(self, slot_type: 'TpyType | None'
                       ) -> 'tuple[str, str] | None':
        """The open parameter `T` of a generic `T | None` slot of the body
        under analysis and the body its refusal names
        (`_opt_slot_owner`), or None where the slot holds no open `T`."""
        func = self.func.current_function
        if not isinstance(func, TpyFunction):
            return None
        opt = generic_opt_trait_type(slot_type)
        param = open_type_param(opt.inner) if opt is not None else None
        if param is None or param.name not in self.body_open_type_params():
            return None
        return param.name, self._opt_slot_owner(func)

    def note_callable_result(self, expr: 'TpyExpr', label: str,
                             result: 'TpyType | None') -> None:
        """A call of a callable value whose result is a generic `T | None`,
        the def form `opt_val_or_ptr_t<T>`: where `T` is None or an Optional
        that form is no Optional of `T` (`own_copy.OptSlotRule.COLLAPSE`); in
        a concrete body, the substituted one over such a `T` (`None | None`,
        `(X | None) | None`) is refused at once."""
        if not self.slot_step_commits():
            return
        func = self.func.current_function
        if not isinstance(func, TpyFunction):
            return
        bare = slot_optional(result)
        if bare is not None and opt_payload_collapses(bare.inner):
            shown = resolve_int_literals(own_copy.shown_type(bare.inner),
                                         self.default_int_for_literal)
            raise self.error(
                f"calling {_callee_label(expr, label)} is not supported yet: "
                f"its `T | None` result has `T = {shown}`", expr)
        slot = self._open_opt_slot(result)
        if slot is None:
            return
        if isinstance(getattr(expr, "func", None), TpyName):
            params = {pname for pname, _ in func.params}
            kind = "parameter" if label in params else "local"
            binding = f"{kind} '{label}' result"
        elif getattr(expr, "method", "__call__") != "__call__":
            binding = f"field '{label}' result"
        else:
            binding = "callable's result"
        param, owner = slot
        self.add_own_copy_obligation(own_copy.OptTraitSlot(
            param, binding, owner, rule=own_copy.OptSlotRule.COLLAPSE))

    def class_owns(self, names: 'set[str]') -> bool:
        """Whether a per-instantiation verdict over `names` is decided by
        the enclosing class's type parameters alone -- the class's
        instantiation answers it, a call of the member does not again. A
        method re-declaring its class's parameter names the class's."""
        if not names or self.record_ctx.record is None:
            return False
        open_params = self.body_open_type_params()
        return names <= (set(self.record_ctx.type_params or ())
                         & open_params)

    def add_own_copy_obligation(self, obligation) -> None:
        """Record a per-instantiation obligation of the body under
        analysis, with whether its class answers it (`class_owns`)."""
        self.own_copy_obligations.append(replace(
            obligation, of_class=self.class_owns(
                own_copy.obligation_params(obligation))))

    def open_param_owner(self, names: 'set[str]') -> tuple[str, bool]:
        """The generic a per-instantiation verdict over this body's open
        type parameters `names` names, and whether it is the class: the
        enclosing class where one of them is the class's (a method
        re-declaring its class's parameter names the class's), else the
        body's root function."""
        rec = self.record_ctx.record
        if rec is not None and names & set(self.record_ctx.type_params or ()):
            return rec.name, True
        return getattr(self.func.body_root, "name", "?"), False

    def own_copy_mark(self) -> tuple[int, int, int]:
        """Where the body about to be analyzed starts contributing."""
        return (len(self.own_copy_obligations), len(self.own_copy_forwards),
                len(self.own_copy_inner_spans))

    def own_copy_drain(self, mark: tuple[int, int, int]) -> tuple[tuple, tuple]:
        """The obligations and instantiation forwards the body recorded."""
        inner = self.own_copy_inner_spans[mark[2]:]

        def outside(index: int, which: int) -> bool:
            return not any(s[which][0] <= index < s[which][1] for s in inner)
        obligations = tuple(
            o for i, o in enumerate(self.own_copy_obligations[mark[0]:], mark[0])
            if outside(i, 0))
        seen: set = set()
        forwards = []
        for i, edge in enumerate(self.own_copy_forwards[mark[1]:], mark[1]):
            # None: a discarded generator expression's frame edge.
            if edge is None or not outside(i, 1):
                continue
            key = edge.key()
            if key in seen:
                continue
            seen.add(key)
            forwards.append(edge)
        forwards = tuple(forwards)
        return obligations, forwards

    def collapse_duplicate_diagnostics(self) -> None:
        """Drop exact repeats (`distinct_diagnostics`) once the workspace
        step has promoted the copy obligations.

        Not in the recording methods above: a body's settlement merges its
        copy diagnostics into the body's own span of the list, which starts
        at an index (`copies_from`) a recorder that skipped a duplicate
        would shift.
        """
        self.diagnostics[:] = distinct_diagnostics(self.diagnostics)

    @property
    def types_sealed(self) -> bool:
        """The module's records are solved (its `types` seal): the records
        registered afterwards (a builder expansion's) are solved as one group
        when the expansion ends (`TypeRegistrar.late_group`). The phase is
        completed at the solve, before the inheritance step."""
        return self.completed_phase >= PHASE_TYPES_SEALED

    @contextmanager
    def deferring_trait_checks(self, window: str | None = None) -> 'Iterator[None]':
        """While records being registered are not solved yet: a check that
        reads a trait queues (`after_types`) until `drain_after_types`, and
        the trait window `window` (the module's by default) is open -- inside
        it a trait query is a compiler bug (`facts.records_unsolved`,
        `facts.check_trait_query`). The
        window closes when the block ends, after the solve; an error leaves
        nothing queued."""
        window = window or self.module_name
        self.after_types_checks = []
        open_trait_window(window)
        try:
            yield
        except BaseException:
            self.after_types_checks = None
            raise
        finally:
            close_trait_window(window)

    def after_types(self, check: 'Callable[[], None]') -> None:
        """Run `check` -- one that reads a record trait -- once the records
        being registered are solved: at once when none is pending."""
        # Its own reader, not `records_unsolved`: the queue stays open past
        # the solve, through the inheritance step, and drains at its end.
        if self.after_types_checks is None:
            check()
        else:
            self.after_types_checks.append(check)

    def when_declarations_settled(self, check: 'Callable[[], None]') -> None:
        """Run `check` once every member of the import component has
        registered its declarations and typed its constants: queued until
        `SemanticAnalyzer.close_prerequisites` before that, afterwards once the
        records being registered are solved (`after_types`)."""
        if self.protocols is not None and self.protocols.declarations_settled:
            self.after_types(check)
        else:
            self.settled_checks.append(check)

    def drain_after_types(self) -> None:
        pending, self.after_types_checks = self.after_types_checks, None
        for check in pending or ():
            check()

    def nocopy_parts(self, typ: TpyType) -> 'Iterator[tuple[tuple, str, TpyType]]':
        """The parts of `typ` whose nocopy makes it nocopy (`is_type_nocopy`),
        one level deep, in the order a cause is named: a wrapper's wrapped
        type, a tuple's elements, a recursive alias's alternatives; for a
        record its fields, then its type arguments (none past a __copy__),
        then its bases. Each as (key, label, part), key ("wrapped",),
        ("inner",), ("element", i, e), ("alternative", m), ("field", name,
        type), ("type_arg", arg) or ("base", base). A Send / Sync marker is
        transparent (`unwrap_send_sync`), here as in every trait walk."""
        typ = unwrap_send_sync(typ)
        if isinstance(typ, (ReadonlyType, OwnType)):
            yield ("wrapped",), str(typ.wrapped), typ.wrapped
            return
        if isinstance(typ, OptionalType):
            yield ("inner",), str(typ.inner), typ.inner
            return
        if isinstance(typ, TupleType):
            for i, e in enumerate(typ.element_types):
                if isinstance(e, TpyType):
                    yield ("element", i, e), f"element {i}: {e}", e
            return
        if isinstance(typ, RecursiveAliasInstanceType):
            for m in (recursive_union_alternatives(typ) or ()):
                if isinstance(m, TpyType):
                    yield ("alternative", m), str(m), m
            return
        record = self.registry.get_record_for_type(typ)
        if record is not None:
            for f in record.fields:
                yield ("field", f.name, f.type), f"field '{f.name}: {f.type}'", f.type
        if (isinstance(typ, NominalType) and typ.type_args
                and not (record is not None and record.has_copy)):
            for a in typ.type_args:
                if isinstance(a, TpyType):
                    yield ("type_arg", a), f"type argument '{a}'", a
        if record is not None:
            for p in record.parents:
                yield ("base", p), f"base '{p}'", p

    def nocopy_first_cause(self, typ: TpyType) -> 'tuple[tuple, str, TpyType] | None':
        """The first of `nocopy_parts` that is nocopy, or None (copyable, or
        nocopy by its own shape: a declaration, a frame). A readonly / Own
        wrapper is looked through: the cause is its wrapped type's."""
        while isinstance(typ, (ReadonlyType, OwnType)):
            typ = typ.wrapped
        for part in self.nocopy_parts(typ):
            if self.is_type_nocopy(part[2]):
                return part
        return None

    def nocopy_leaf_reason(self, typ: TpyType,
                           declared_at: 'Callable[[RecordInfo], str | None] | None' = None,
                           ) -> str:
        """Why `typ` is nocopy by its own shape, for a chain's leaf;
        `declared_at(record)` names where a record is declared."""
        if isinstance(typ, ConcreteFrameType):
            return "a generator or coroutine object"
        record = self.registry.get_record_for_type(typ)
        if record is not None and record.declared_nocopy:
            where = declared_at(record) if declared_at is not None else None
            return "declared @nocopy" + (f" at {where}" if where else "")
        return "non-copyable"

    def nocopy_reason(self, typ: TpyType) -> str:
        """Return a human-readable reason why a type is nocopy: its first
        cause (`nocopy_first_cause`), or "@nocopy type 'X'" for a record
        whose own declaration is the cause. A Send / Sync marker names
        the type it wraps."""
        typ = unwrap_send_sync(typ)
        inner = unwrap_readonly(typ)
        if isinstance(inner, OwnType):
            inner = inner.wrapped
        if self.registry.get_record_for_type(inner) is None:
            return f"non-copyable type '{typ}'"
        first = self.nocopy_first_cause(typ)
        key = first[0] if first is not None else None
        if key is not None and key[0] == "field":
            return (f"non-copyable type '{typ}' (field '{key[1]}' "
                    f"has non-copyable type '{key[2]}')")
        if key is not None and key[0] == "type_arg":
            return (f"non-copyable type '{typ}' (type argument "
                    f"'{key[1]}' is non-copyable)")
        if key is not None and key[0] == "base":
            return (f"non-copyable type '{typ}' (parent '{key[1]}' "
                    f"is non-copyable)")
        return f"@nocopy type '{typ}'"

    def check_coro_move_unstarted(self, expr: 'TpyExpr', what: str) -> None:
        """Reject moving a bound coroutine a method call may have started."""
        if not isinstance(expr, TpyName):
            return
        line = self.func.started_coro_locals.get(expr.name)
        if line is None:
            return
        raise self.error(
            f"cannot move coroutine '{expr.name}' {what}: the call on "
            f"line {line} may have started it, and a started coroutine "
            f"cannot be moved; await it where it is, or bind a new "
            f"coroutine to a new name",
            expr)

    def is_type_nocopy(self, typ: TpyType) -> bool:
        """Check if a type is nocopy, recursively unwrapping wrappers and generics.

        For generic instantiations like Box[NocopyType], checks whether any
        type argument is nocopy. Respects __copy__ escape hatch: if the
        containing record defines __copy__, type-arg nocopy is suppressed.
        """
        if FACT_CHECKS:
            check_trait_query("nocopy")
        typ = unwrap_send_sync(typ)
        if isinstance(typ, ReadonlyType):
            return self.is_type_nocopy(typ.wrapped)
        if isinstance(typ, OwnType):
            return self.is_type_nocopy(typ.wrapped)
        # A generator / coroutine object is non-copyable by the language's
        # own rule, as a @nocopy record is by its declaration.
        if isinstance(typ, ConcreteFrameType):
            return True
        if isinstance(typ, OptionalType):
            return self.is_type_nocopy(typ.inner)
        if isinstance(typ, TupleType):
            for e in typ.element_types:
                if isinstance(e, TpyType) and self.is_type_nocopy(e):
                    return True
            return False
        # Generic recursive alias instance: a @nocopy alternative makes the
        # wrapper's std::variant non-copyable. Mirrors the TupleType walk
        # above; uses the unified alternatives accessor. The recursive
        # alternative (e.g. `list[Tree[T]]`) re-enters Tree[T] -- conservative
        # False at the recursion point matches `is_value_type`'s guard.
        if isinstance(typ, RecursiveAliasInstanceType):
            key = (typ.qname, typ.type_args)
            if key in self._evaluating_alias_nocopy:
                return False
            self._evaluating_alias_nocopy.add(key)
            try:
                for m in (recursive_union_alternatives(typ) or ()):
                    if isinstance(m, TpyType) and self.is_type_nocopy(m):
                        return True
                return False
            finally:
                self._evaluating_alias_nocopy.discard(key)
        record = self.registry.get_record_for_type(typ)
        if record is not None and record.is_nocopy:
            return True
        if isinstance(typ, NominalType) and typ.type_args:
            if record is not None and record.has_copy:
                return False
            for arg in typ.type_args:
                if isinstance(arg, TpyType) and self.is_type_nocopy(arg):
                    return True
        return False

    def is_type_non_copyable(self, typ: TpyType) -> bool:
        """Check if a type cannot be copied at C++ level.

        Superset of is_type_nocopy: also counts records with __del__ (which
        deletes copy ops in the generated struct), and walks the parent
        chain for @nocopy or __del__ (which implicitly deletes copy in
        the child). Propagates through record fields and type args.
        Respects __copy__ escape hatch.

        Used to upgrade "copies X into field/container" warnings to errors --
        the generated C++ would otherwise hit a deleted copy ctor.

        Kept separate from is_type_nocopy because the latter is the rule
        the record-trait provider (sema/record_traits.py) derives
        `RecordInfo.is_nocopy` with, and feeds the user-facing "@nocopy"
        diagnostics, where the narrower "user declared intent" meaning is
        wanted. This helper is strictly about "will C++ reject the copy?".
        The walk is `non_copyable_cause`'s.
        """
        return self.non_copyable_cause(typ) is not None

    def non_copyable_cause(self, typ: TpyType) -> tuple | None:
        """Why `typ` cannot be copied at the C++ level (`is_type_non_copyable`),
        or None: the first cause the walk finds, as ("frame",), ("dyn",),
        ("element", e), ("alternative", m), ("declared",), ("nocopy",) (a
        record nocopy through what it holds: `nocopy_first_cause` says why),
        ("del",), ("base", p), ("type_arg", a) or ("field", name, type).
        A wrapper (readonly, Own, Optional, a Send / Sync marker) answers
        its inner type's cause."""
        if FACT_CHECKS:
            check_trait_query("copyability")
        typ = unwrap_send_sync(typ)
        if isinstance(typ, ReadonlyType):
            return self.non_copyable_cause(typ.wrapped)
        if isinstance(typ, OwnType):
            return self.non_copyable_cause(typ.wrapped)
        # A generator or coroutine object is one running frame; CPython
        # refuses to copy one too (TypeError).
        if isinstance(typ, ConcreteFrameType):
            return ("frame",)
        if isinstance(typ, OptionalType):
            return self.non_copyable_cause(typ.inner)
        if isinstance(typ, PendingContainerType):
            # A literal not settled yet holds its parts as the container
            # it spells does.
            return self.non_copyable_cause(typ.spelled(typ.parts()))
        if isinstance(typ, TupleType):
            for e in typ.element_types:
                if isinstance(e, TpyType) and self.non_copyable_cause(e) is not None:
                    return ("element", e)
            return None
        # Mirrors the is_type_nocopy branch: a non-copyable alternative
        # propagates through the wrapper's std::variant. Re-entry returns
        # None to match the value/nocopy recursion guards (the recursive
        # alternative re-enters the same instance).
        if isinstance(typ, RecursiveAliasInstanceType):
            key = (typ.qname, typ.type_args)
            if key in self._evaluating_alias_nocopy:
                return None
            self._evaluating_alias_nocopy.add(key)
            try:
                for m in (recursive_union_alternatives(typ) or ()):
                    if isinstance(m, TpyType) and self.non_copyable_cause(m) is not None:
                        return ("alternative", m)
                return None
            finally:
                self._evaluating_alias_nocopy.discard(key)
        # Abstract @dynamic protocol bases have pure virtuals and the
        # concrete size depends on the dynamic type, so they have no usable
        # copy/move ctor at the C++ level.
        if is_dyn_protocol(typ):
            return ("dyn",)
        record = self.registry.get_record_for_type(typ)
        if record is None:
            return None
        # The class's own copy rule (`RecordInfo.copy_deleted`, what the
        # emitted struct deletes); the cause names which part of it holds.
        if record.copy_deleted:
            if record.is_nocopy:
                return ("declared",) if record.declared_nocopy else ("nocopy",)
            return ("del",)
        if record.has_copy:
            return None
        # Re-entry guard for self-/mutually-referential records: a field or type
        # arg whose type cycles back here (e.g. a tree node `children: list[Node]`)
        # would otherwise recurse forever through the walks below. Conservative
        # None at the recursion point matches the recursive-alias guard above and
        # is_value_type's -- a cycle alone never deletes copy; the answer is
        # decided by the non-cyclic fields/parents the first entry still walks.
        if typ in self._evaluating_record_noncopyable:
            return None
        self._evaluating_record_noncopyable.add(typ)
        try:
            # Inheritance: recurse into each direct parent so each parent's own
            # logic (including its has_copy barrier up its chain) applies
            # independently. For multi-base, any direct parent being non-copyable
            # makes the child non-copyable; for single-parent, parent.has_copy
            # correctly short-circuits the parent's recursion, matching the old
            # `break`-on-has_copy behavior.
            for p in record.parents:
                if self.non_copyable_cause(p) is not None:
                    return ("base", p)
            if isinstance(typ, NominalType) and typ.type_args:
                for arg in typ.type_args:
                    if isinstance(arg, TpyType) and self.non_copyable_cause(arg) is not None:
                        return ("type_arg", arg)
            for f in record.fields:
                if self.non_copyable_cause(f.type) is not None:
                    return ("field", f.name, f.type)
            return None
        finally:
            self._evaluating_record_noncopyable.discard(typ)

    def non_copyable_text(self, typ: TpyType, cause: tuple) -> str:
        """`non_copyable_cause(typ)`'s answer `cause` as a clause: "it is
        declared @nocopy", "field 'b' holds non-copyable 'B'", ..."""
        kind = cause[0]
        if kind == "nocopy":
            # The nocopy walk's first cause, in this clause's phrasing.
            found = self.nocopy_first_cause(typ)
            first = found[0] if found is not None else None
            if first is not None and first[0] in ("base", "field", "type_arg"):
                cause = first
            kind = cause[0]
        if kind == "declared":
            return "it is declared @nocopy"
        if kind == "del":
            return "it defines __del__ and no __copy__ of its own"
        if kind == "base":
            return f"base '{cause[1]}' is non-copyable"
        if kind == "type_arg":
            return f"type argument '{cause[1]}' is non-copyable"
        if kind == "field":
            return f"field '{cause[1]}' holds non-copyable '{cause[2]}'"
        if kind == "element":
            return f"element type '{cause[1]}' is non-copyable"
        if kind == "alternative":
            return f"alternative '{cause[1]}' is non-copyable"
        if kind == "frame":
            return "it is a generator or coroutine object"
        if kind == "dyn":
            return "it is a @dynamic protocol"
        return f"'{typ}' is non-copyable"

    def local_decl_type(self, name: str) -> TpyType | None:
        """The local's DECLARED slot type -- what the slot may hold, which a
        later rebind does not change.

        `var_types` carries the deduction and OwnType overrides stamped on the
        decl node (a pending literal resolved after the fact lands there), so
        it wins over the raw annotation. Returns None for a name with no
        declaration of its own -- a parameter, a loop variable, a global.
        Every consumer that asks what a local's slot holds reads this: the
        namespace binding answers the narrower "what was last stored".
        """
        decl = self.func.var_decl_by_name.get(name)
        if decl is None:
            return None
        t = self.var_types.get(decl)
        if t is None and isinstance(decl.type, TpyType):
            t = decl.type
        return t

    def get_expr_type(self, expr: TpyExpr) -> TpyType | None:
        """Get the cached type of an expression, stripping Ref and Own.

        Ref/Own are internal annotations for reference provenance and
        ownership; callers that need bare types (codegen, type resolution,
        narrowing) should not see them.  ReadonlyType is preserved because
        codegen needs it for const emission.  The assignment handler uses
        the analyze_expr return value directly (which preserves Ref/Own)
        for copy-warning detection.
        """
        typ = self.expr_types.get(expr)
        if typ is None:
            return None
        typ = unwrap_ref_type(typ)
        if isinstance(typ, OwnType):
            typ = typ.wrapped
        return typ

    def get_raw_expr_type(self, expr: TpyExpr) -> TpyType | None:
        """Get the cached type of an expression WITHOUT stripping qualifiers.

        Used by copy-warning detection to see Ref/Own qualifiers.
        """
        return self.expr_types.get(expr)

    def container_record(self, literal_id: int
                         ) -> 'ContainerLiteralInfo | None':
        """The record of the container literal `literal_id` names."""
        return self.container_literals.get(literal_id)

    def list_literal(self, literal_id: int | None) -> ListLiteralInfo | None:
        """The record of the list literal `literal_id` names: the one a
        list's representation facts (Array or list) are kept on."""
        rec = self.container_literals.get(literal_id)
        return rec if isinstance(rec, ListLiteralInfo) else None

    def own_literal_id(self, expr: TpyExpr,
                       typ: TpyType | None = None) -> int | None:
        """The literal id the type `expr`'s analysis returned (`typ`, by
        default its record's) names, when that literal record is `expr`'s
        own."""
        if typ is None:
            rec = self.analysis_records.get(expr)
            if rec is None:
                return None
            typ = rec.typ
        lid = getattr(unwrap_qualifiers(typ), "literal_id", None)
        info = self.container_literals.get(lid) if lid is not None else None
        return lid if info is not None and info.expr is expr else None

    def set_expr_type(self, expr: TpyExpr, typ: TpyType) -> None:
        """Cache the type of an expression."""
        if _ASSERT_BINDER_CARRIERS:
            assert_no_binder_carrier(typ, "an expression's type")
        self.expr_types[expr] = typ
        self.note_composite_leaves(typ)
        # A COMPOSITE carrying a Pending* leaf (a non-array comprehension's
        # `list[Pending]`, a tuple of list literals) is read straight off this
        # cache by the var-decl codegen fallback; record it so resolve_all can
        # finalize just this node rather than sweep the module-wide cache.
        # CROSS-PASS INVARIANT: a BARE Pending* literal is excluded here ONLY
        # because it is a tracked literal whose own cache entry is rewritten to
        # the resolved type by _apply_container_resolution (which runs before
        # _finalize_pending_in_bindings). If a future path ever caches a bare
        # Pending* for a node that does NOT flow through that resolution, this
        # exclusion would silently skip it and reintroduce the codegen crash --
        # the recorded-composite completeness check in
        # _finalize_pending_in_bindings guards the composite half of that.
        # contains_pending_leaf fast-returns on leaves.
        if not isinstance(typ, PENDING_CONTAINER_TYPES) and (
                contains_pending_leaf(typ) or nests_pending_view(typ)):
            self.func.pending_composite_exprs.append(expr)
        elif (isinstance(typ, PENDING_CONTAINER_TYPES)
              and (any(isinstance(p, UnknownElementType)
                       for p in typ.parts())
                   or typ.inner_types())):
            # A read of a container literal whose cells decide its leaves
            # (its inner types are its parts holding them), or of an empty
            # one, which may be typed before its cells are born: the record
            # names the type it resolves to.
            self.func.pending_container_exprs.append(expr)

    def record_branch_decls(self, stmt: TpyStmt, mapping: dict, *,
                            per_arm: bool = False) -> dict:
        """Declare `mapping`'s locals in front of `stmt` in the body's
        placement table (`per_arm`: in each arm of `stmt`), whose dicts
        resolve_all settles. Incremental callers keep mutating the one dict
        returned."""
        for typ in mapping.values():
            if typ is not None:
                self._force_branch_decl_lists(typ)
        if not per_arm:
            # Declared in front of `stmt`: the block that holds it. A `stmt`
            # off the open stack (an arm's own statement) keeps the deeper
            # depth, which only owns a view more often.
            for i, open_stmt in enumerate(self.func.compound_stack):
                if open_stmt is stmt:
                    for name in mapping:
                        self.func.decl_block_depth[name] = i
                    break
        return self.func.placement.record(stmt, mapping, per_arm=per_arm)

    def _force_branch_decl_lists(self, typ: TpyType) -> None:
        """Force pending list literals reaching a branch-decl slot off the
        Array optimization: sibling branches may bind literals of different
        sizes into the one pre-declared slot (the snapshot sees only one
        literal, and a handler/arm bind is not a visible reassignment), so
        only the plain list form is size-safe."""
        if isinstance(typ, PendingListType):
            info = self.list_literal(typ.literal_id)
            if info is not None:
                info.is_mutated = True
            # inner_types() does not traverse a Pending's element type, and
            # a nested literal ([[1, 2]] vs [[3]]) has the same shared-slot
            # size hazard one level down.
            self._force_branch_decl_lists(typ.element_type)
        for inner in typ.inner_types():
            self._force_branch_decl_lists(inner)

    def default_int_for_literal(
        self,
        typ: TpyType,
        warn_node: TpyExpr | TpyStmt | None = None,
        rebinding: bool = False,
        operand: bool = False,
        argument: bool = False,
    ) -> TpyType:
        """Resolve configured default-int, with range-safe fallback for
        literals; the warning says whether the literal gives a variable its
        first type, promotes one (`rebinding`), makes the operation it is
        an operand of compute in `int` (`operand`), or is passed as `int`
        to a parameter that does not fix its type (`argument`)."""
        if not isinstance(typ, IntLiteralType):
            return self.default_int_type
        default_tr = int_traits_of(self.default_int_type)
        if (
            default_tr is not None
            and typ.value is not None
            and not (default_tr.min_value <= typ.value <= default_tr.max_value)
        ):
            if warn_node is not None:
                v = typ.value
                if operand or argument:
                    fixes = (f"int64({v}) or int({v})"
                             if -(2**63) <= v < 2**63 else f"int({v})")
                    what = ("the argument is passed as int (BigInt)"
                            if argument else
                            "the operation computes in int (BigInt)")
                    what = f"{what}. Write {fixes} to state the type"
                else:
                    what = ("promoting variable to int (BigInt)" if rebinding
                            else "inferring int (BigInt)")
                self.warning(
                    f"Integer literal {v} is outside default "
                    f"{self.default_int_type} range; {what}.",
                    warn_node,
                )
            return BIGINT
        return self.default_int_type

    def register_operation(self, op: PendingOperation | PendingLoop) -> None:
        """Have the body's settle write the record of `op`."""
        if self.func.settled:
            raise AssertionError(
                "Internal error: operation analyzed after its body settled",
                op.node)
        self.func.pending_operations.append(op)

    def operation(self, node: TpyBinOp) -> Comparison:
        """Which function comparison or membership test `node` runs."""
        record = self.operations.get(node)
        if record is None:
            raise AssertionError(
                "Internal error: comparison without a record", node.loc)
        return record

    def loop(self, node: TpyForEach | TpyComprehensionGenerator) -> LoopSteps:
        """Which functions loop or comprehension clause `node` runs."""
        record = self.operations.get(loop_key(node))
        if record is None:
            raise AssertionError("Internal error: loop without a record",
                                 node.iterable.loc)
        return record

    def reset_function_tracking(self) -> None:
        """Reset all per-function tracking state."""
        self.func = FunctionTrackingState()

    def save_function_state(self) -> FunctionTrackingState:
        """Snapshot per-function state (for nested-def and trial isolation).

        The restore installs the SNAPSHOT, so anything the enclosing analysis
        goes on using must survive the round trip as ITSELF. Two groups do:
        the live scope, namespaces and function node (`LIVE_HANDLE_FIELDS`),
        carried over unchanged; and every parse node and registry
        `FunctionInfo` the copy reaches, wherever it sits -- an identity KEY
        (`IdentityMap` / `IdentitySet`, e.g. `pre_analyzed_method_args`), a
        container value, or an attribute of a state object. Each
        `__deepcopy__` says why. Callers get the live handles back from
        `restore_function_state` and must not re-attach them themselves.
        """
        return deepcopy(self.func)

    def restore_function_state(self, saved: FunctionTrackingState) -> None:
        """Restore per-function state from a snapshot."""
        self.func = saved

    @contextmanager
    def reenter(self, parked: ParkedFunctionState
                ) -> Iterator[FunctionTrackingState]:
        """Run a post-body check under the function state, node, scope and
        namespace `parked` kept; the live state, and what the parked state
        itself held, come back after."""
        live, state = self.func, parked.state
        kept = (state.current_function, state.current_scope, state.current_ns)
        self.restore_function_state(state)
        state.current_function = parked.func
        state.current_scope = parked.scope
        state.current_ns = parked.ns
        try:
            yield state
        finally:
            (state.current_function, state.current_scope,
             state.current_ns) = kept
            self.restore_function_state(live)

    @property
    def expr_slot_hint(self) -> 'SlotHint | None':
        """The hint in force for the expressions analyzed now. A fill-only
        hint (`SlotHint.fill`) is not one: it types only its own argument
        node, which asks for it through `slot_hint_at`."""
        h = self.current_slot_hint
        return None if h is not None and h.is_fill else h

    @property
    def expr_type_hint(self) -> TpyType | None:
        """The type of `expr_slot_hint`, for readers that ask no provenance."""
        return self.expr_slot_hint.type if self.expr_slot_hint else None

    def slot_hint_at(self, expr: 'TpyExpr') -> 'SlotHint | None':
        """The hint `expr` itself is analyzed under: the one in force, or a
        fill-only hint set for exactly this node."""
        h = self.current_slot_hint
        if h is not None and h.is_fill:
            return h if h.fill_node is expr else None
        return h

    @contextmanager
    def slot_hint_scope(self, hint: 'SlotHint | None') -> Iterator[None]:
        saved = self.current_slot_hint
        self.current_slot_hint = hint
        try:
            yield
        finally:
            self.current_slot_hint = saved

    @property
    def at_query(self) -> bool:
        """Whether what is analyzed now is only asked (`ProbeSlot.QUERY`):
        a type question, never an analysis of the program's nodes."""
        return self.probe_slot is ProbeSlot.QUERY

    @property
    def at_probe_slot(self) -> bool:
        """Whether the expressions analyzed now meet a slot that does not
        commit (`probe_slot`)."""
        return self.probe_slot is not ProbeSlot.COMMITTED

    @contextmanager
    def probe_slot_scope(self, probing: 'bool | ProbeSlot') -> Iterator[None]:
        """Analyze under an overload probe's slot, or -- `probing` False --
        at a committed one: a winner's receive, a body analyzed once
        whatever slot its node meets. Inside a query either stays a query:
        nothing under it commits, and the trial around it rolls back what
        a body analyzed there."""
        saved = self.probe_slot
        if isinstance(probing, ProbeSlot):
            self.probe_slot = probing
        elif saved is ProbeSlot.QUERY:
            pass
        elif not probing:
            self.probe_slot = ProbeSlot.COMMITTED
        else:
            self.probe_slot = ProbeSlot.PROBE
        try:
            yield
        finally:
            self.probe_slot = saved

    def slot_step_commits(self) -> bool:
        """Whether the slot step running now writes what its committed slot
        owns -- the ownership records, the coercions, the pending
        settlements: always at the committed slot, never under a query, and
        at an overload probe unless the step is that of a node open to its
        slot."""
        if self.probe_slot is ProbeSlot.COMMITTED:
            return True
        if self.probe_slot is ProbeSlot.QUERY:
            return False
        return self.probe_step_commits is None or self.probe_step_commits()

    def assert_slot_effect(self, what: str) -> None:
        """Under the test harness, a record a slot step writes at a slot
        that does not commit (`slot_step_commits`) is an internal error:
        its writer missed the gate."""
        if _ASSERT_SLOT_EFFECTS and not self.slot_step_commits():
            raise AssertionError(
                f"Internal error: {what} written at a slot that does not "
                f"commit ({self.probe_slot.name.lower()})")

    @contextmanager
    def record_scope(self, record: 'TpyRecord') -> Iterator[None]:
        """Analysis under class `record`: its methods' bodies, a field
        default's storage twin, a check of its fields -- with its type
        parameters, their kinds and bounds in scope, and `super()` resolving
        against it."""
        saved = self.record_ctx
        self.record_ctx = RecordContext(
            record, record.type_params or None,
            record.type_param_bounds or None)
        try:
            yield
        finally:
            self.record_ctx = saved

    @contextmanager
    def default_check_scope(self, *, query: bool = False) -> Iterator[None]:
        """The analysis of a default at one slot (`DefaultJudge.land`): a
        function state of its own, committed, whose landings and takings are
        published at exit and whose warnings are dropped -- a default
        commits nothing else; no body settles it, so its analysis settles itself
        (`DefaultJudge._slot_analysis`). An error the
        analysis reports is raised at the default. Under `query` the
        analysis commits into its own function state alone and nothing is
        published (`DefaultJudge.check_at`): the verdict reads the
        conversion and the member the committed analysis decides."""
        saved_func, saved_probe = self.func, self.probe_slot
        saved_takings = self.module_takings, self.taken_at, self.asked_takings
        self.module_takings, self.taken_at = IdentityMap(), IdentityMap()
        saved_settled, self.module_settled = self.module_settled, IdentityMap()
        if query:
            self.asked_takings = None
        before = len(self.diagnostics)
        self.func = FunctionTrackingState()
        self.probe_slot = ProbeSlot.COMMITTED
        failed = True
        try:
            yield
            failed = False
        finally:
            held = HeldDefault(self.func.union_landings, self.module_takings)
            held_settled = (self.module_settled, self.func.body_settled)
            self.func, self.probe_slot = saved_func, saved_probe
            self.module_takings, self.taken_at, self.asked_takings = (
                saved_takings)
            self.module_settled = saved_settled
            reported = self.diagnostics[before:]
            del self.diagnostics[before:]
            error = next((d for d in reported
                          if d.level is DiagnosticLevel.ERROR), None)
            if not query and not failed and error is None:
                for table in held_settled:
                    merge_settled(self.module_settled, table)
                if self.held_default_landings is not None:
                    self.held_default_landings.append(held)
                else:
                    self.publish_held_landings([held])
        if error is not None:
            raise SemanticError(error.message, error.loc)

    def publish_filled_value(self, value: TpyExpr) -> None:
        """Publish `value`, filled from a default, and every coercion
        under it (`filled_defaults`)."""
        self.filled_defaults.add(value)
        while isinstance(value, TpyCoerce):
            value = value.expr
            self.filled_defaults.add(value)

    @contextmanager
    def default_landings_held(self) -> 'Iterator[list[HeldDefault]]':
        """Defaults checked in this scope hold what they commit in the list
        yielded, for `publish_held_landings` once it is known whether a C++
        declaration renders them."""
        saved = self.held_default_landings
        held: list[HeldDefault] = []
        self.held_default_landings = held
        try:
            yield held
        finally:
            self.held_default_landings = saved

    def publish_held_landings(self, held: 'list[HeldDefault]') -> None:
        for default in held:
            publish_landings(default.landings, self.union_landings)
            merge_takings(self, default.takings)

    def assert_union_boundary(self) -> None:
        """Under the test harness, a committing check that lands a value
        in a union member with no receiving boundary is an internal error:
        the conversion would find no member to read."""
        if _ASSERT_SLOT_EFFECTS:
            raise AssertionError(
                "Internal error: a union member landed by a committing "
                "check with no receiving boundary")

    def def_reach(self, name: str, enclosing: bool = False) -> 'Reach':
        """What a read of nested-def name `name` reaches here, from the
        lexical structure (`def_reach.py`): for a read in this function's
        body, at the statement under analysis; for one in a nested def's
        body (`enclosing`), at that def in the enclosing function."""
        fs = self.func
        func = fs.current_function
        if not isinstance(func, TpyFunction):
            return Reach()
        stmt = fs.borrow_tracker.current_stmt
        if enclosing:
            outer = self.enclosing_function()
            if outer is None:
                return Reach()
            site = def_reach(self.def_reach_cache, outer).by_func.get(func)
            if site is None:
                return Reach()
            func, stmt = outer, site
        if stmt is None:
            return Reach()
        return reach_at(self.def_reach_cache, func, name, stmt)

    def nested_def_rebinds(self, stmt: 'TpyNestedDef') -> bool:
        """Whether nested def `stmt` rebinds a name an earlier def of this
        body binds in its own block or an enclosing one -- the same reach
        a read at `stmt` would have."""
        func = self.func.current_function
        if not isinstance(func, TpyFunction):
            return False
        reach = reach_at(self.def_reach_cache, func, stmt.func.name, stmt)
        return reach.reached is not None

    def visible_nested_def(self, name: str) -> 'TpyNestedDef | None':
        """The nested def of this body a read of `name` reaches here."""
        if name not in self.func.nested_def_nodes:
            return None
        return self.def_reach(name).reached

    def record_nested_def(self, stmt: 'TpyNestedDef') -> None:
        """Register nested def `stmt`, bound where it is analyzed."""
        self.func.nested_def_nodes.setdefault(stmt.func.name, []).append(stmt)

    def mark_nested_def_escape(self, name: str, *,
                               at_parameter: bool = False) -> None:
        """The nested def `name` reaches here escapes: its value reaches a
        type-erased `Callable` or a return, so it is materialized as a
        closure object. `at_parameter`: the `Callable` is a call's
        parameter."""
        self.assert_slot_effect("a nested def's escape")
        node = self.visible_nested_def(name)
        if node is not None:
            self.func.nested_def_escapes.add(node)
            if not at_parameter:
                node.escapes_without_parameter = True

    def record_closure_captured_defs(self, closure: 'TpyNestedDef | TpyLambda',
                                     captured: 'Iterable[str]') -> None:
        """Which of this body's nested defs `closure` captures: an escaping
        closure carries them along, so they escape with it."""
        found = {}
        for name in captured:
            node = self.visible_nested_def(name)
            binding = (self.func.current_ns.lookup(name)
                       if self.func.current_ns is not None else None)
            if (node is not None and isinstance(binding, NameBinding)
                    and binding.kind == BindingKind.FUNCTION):
                found[name] = node
        if found:
            self.func.closure_captured_defs[closure] = found
        else:
            self.func.closure_captured_defs.pop(closure, None)

    def mark_representational_param(self, name: str) -> None:
        """Type parameter `name` met a coercion its structural conformers
        need an adapter for (`FunctionInfo.representational_type_params`)."""
        self.assert_slot_effect("a representational type parameter")
        self.func.current_representational_params.add(name)

    def call_scope_of(self, cells: 'list[PendingNumCell]'
                      ) -> OpenCallArgs | None:
        """The innermost open call whose arguments handed over one of
        `cells` (`OpenCallArgs.cells`): the call they are an argument of,
        whatever call is innermost now."""
        ids = {id(c) for c in cells}
        for scope in reversed(self.open_call_args):
            if any(id(c) in ids for c in scope.cells):
                return scope
        return None

    def call_scope_of_node(self, node: TpyExpr) -> OpenCallArgs | None:
        """The innermost open call `node` is an argument node of."""
        for scope in reversed(self.open_call_args):
            if any(n is node for n in scope.nodes):
                return scope
        return None

    @contextmanager
    def trial_scope(self) -> Iterator[None]:
        """Snapshot/restore for tentative semantic analysis (e.g. per-candidate
        lambda body trial under Regime C overload resolution).

        Wraps a body of analysis work whose state changes must be rolled back
        unconditionally on exit -- both on success and on exception.

        Snapshotted surfaces:

        - Per-function state (FunctionTrackingState) -- includes call_edges,
          mutated/struct/addr-escape/returned param sets, self-mutation flags,
          borrow tracker, definitely_assigned, narrowed_types, etc. Deep-copied
          since FunctionTrackingState contains nested mutable containers. The
          live scope, namespaces and function node are NOT part of the rollback
          -- `save_function_state` hands them back as themselves; the trial
          binds only into the lambda's own child scope/namespace.
        - Module-level type cache (``expr_types``), the analysis records
          (``analysis_records``), the operation records (``operations``)
          and the literal/view
          counters and registries (``literal_counter``,
          ``container_literals``, ``pending_generic_counter``,
          ``str_var_counter``, ``str_vars``, ``bytes_var_counter``,
          ``bytes_vars``).
        - The diagnostics list -- truncated to its pre-trial length so
          warnings/errors emitted during a rejected trial don't leak into
          the user-visible output.
        - The deferred lambda borrow checks, truncated the same way.
        - The recorded slot reads (``slot_reads``), Final reads
          (``final_reads``) and filled arguments (``filled_defaults``): the
          trial records into copies, dropped with it.
        - The module's settled types (``module_settled``): a body the trial
          settles moves its records into a table of the trial's own.

        Lambda AST mutations (``inferred_param_types``, ``inferred_return_type``,
        ``captured_names``, ``captures_by_value``) are the caller's
        responsibility -- save and restore them around the trial. They are
        not part of SemanticContext state.
        """
        saved_func = self.save_function_state()
        saved_expr_types = self.expr_types.copy()
        saved_records = self.analysis_records.copy()
        # The trial records into a map of its own, dropped with it.
        saved_operations = self.operations
        self.operations = IdentityMap()
        saved_literal_counter = self.literal_counter
        saved_container_literals = dict(self.container_literals)
        saved_pending_generic_counter = self.pending_generic_counter
        saved_str_var_counter = self.str_var_counter
        saved_str_vars = dict(self.str_vars)
        saved_bytes_var_counter = self.bytes_var_counter
        saved_bytes_vars = dict(self.bytes_vars)
        saved_diagnostics_len = len(self.diagnostics)
        saved_obligations_len = len(self.own_copy_obligations)
        saved_noted = IdentityMap(
            (k, set(self.composite_leaves_noted[k]))
            for k in self.composite_leaves_noted)
        saved_lambda_checks_len = len(self.pending_lambda_borrow_checks)
        saved_sync_checks_len = len(self.pending_closure_sync_checks)
        saved_binding_lens = (len(self.loop_binders), len(self.binding_writes),
                              len(self.binding_edges))
        # What the trial reads is the trial's: it analyzes the live nodes.
        saved_slot_reads = self.slot_reads
        self.slot_reads = saved_slot_reads.copy()
        saved_final_reads = self.final_reads
        self.final_reads = IdentitySet(saved_final_reads)
        saved_filled = self.filled_defaults
        self.filled_defaults = IdentitySet(saved_filled)
        # A settled body's records move to the module's table: a trial's
        # land in one of its own, dropped with it.
        saved_settled, self.module_settled = self.module_settled, IdentityMap()
        self.trial_depth += 1
        try:
            yield
        finally:
            self.trial_depth -= 1
            self.slot_reads = saved_slot_reads
            self.final_reads = saved_final_reads
            self.filled_defaults = saved_filled
            self.module_settled = saved_settled
            del self.pending_lambda_borrow_checks[saved_lambda_checks_len:]
            del self.pending_closure_sync_checks[saved_sync_checks_len:]
            del self.loop_binders[saved_binding_lens[0]:]
            del self.binding_writes[saved_binding_lens[1]:]
            del self.binding_edges[saved_binding_lens[2]:]
            self.restore_function_state(saved_func)
            self.expr_types.clear()
            self.expr_types.update(saved_expr_types)
            self.analysis_records.clear()
            self.analysis_records.update(saved_records)
            self.operations = saved_operations
            self.literal_counter = saved_literal_counter
            self.container_literals.clear()
            self.container_literals.update(saved_container_literals)
            self.pending_generic_counter = saved_pending_generic_counter
            self.str_var_counter = saved_str_var_counter
            self.str_vars.clear()
            self.str_vars.update(saved_str_vars)
            self.bytes_var_counter = saved_bytes_var_counter
            self.bytes_vars.clear()
            self.bytes_vars.update(saved_bytes_vars)
            del self.diagnostics[saved_diagnostics_len:]
            self._drop_composite_leaves_since(saved_obligations_len)
            self.composite_leaves_noted = saved_noted

    def _drop_composite_leaves_since(self, start: int) -> None:
        """Drop the composite-leaf refusals recorded from obligation `start`
        on (a rolled-back trial's), re-pointing the inner spans past it."""
        tail = self.own_copy_obligations[start:]
        kept = [not isinstance(o, own_copy.OwnCompositeLeaf) for o in tail]
        if all(kept):
            return
        new_index = [start]
        for keep in kept:
            new_index.append(new_index[-1] + keep)

        def moved(i: int) -> int:
            return i if i < start else new_index[i - start]
        self.own_copy_obligations[start:] = [
            o for o, keep in zip(tail, kept) if keep]
        self.own_copy_inner_spans[:] = [
            ((moved(a), moved(b)), fw)
            for (a, b), fw in self.own_copy_inner_spans]

    def binding_site(self, name: str) -> object:
        """`FunctionTrackingState.binding_site` of the live function."""
        return self.func.binding_site(name)

    def record_loop_sources(self, site: object, iterable: TpyExpr,
                            loans: 'Iterable[StorageKey]',
                            elems: 'list[list[StorageKey]] | None') -> None:
        """Record what loop binding `site` iterates (`LoopSources`), each
        root resolved HERE, before the binding shadows it, and each member
        path's fact decided here, from its root's type at the loop."""
        def sources(keys: 'Iterable[StorageKey]') -> tuple[SitedKey, ...]:
            return tuple(self.sited_here(k) for k in keys)
        loan_srcs = sources(loans)
        # An iterable no proven loan names (a borrowing accessor hop, a
        # property getter with no `return_borrows_from`, a callee whose
        # facts are pending) still hands out its holder's storage.
        reach = loan_srcs or sources(
            StorageKey.of_name(n) for n in storage_roots(
                iterable, Use.HOLDER, None, MayLend(self)).writes().names)
        self.loop_var_iterable[site] = LoopSources(
            loan_srcs, reach,
            tuple(sources(e) for e in elems) if elems is not None else None)

    def loop_sources_of(self, name: str) -> 'LoopSources | None':
        """What the loop binding a read of `name` here resolves to
        iterates, or None when it is no loop binding."""
        site = self.binding_site(name)
        return (self.loop_var_iterable.get(site)
                if site is not None else None)

    def loop_var_sources(self, name: str) -> list[StorageKey]:
        """The storage the iteration loans of the loop binding `name`
        resolves to are filed under (empty for any other name)."""
        srcs = self.loop_sources_of(name)
        return [s.key for s in srcs.loans] if srcs is not None else []

    def storage_climb(self, key: StorageKey | SitedKey, *,
                      through_field: bool = False,
                      via_element: bool = False, borrows: bool = True,
                      proven_only: bool = False,
                      members: bool | None = None,
                      self_is_root: bool = False,
                      fallback: bool = True,
                      handles: bool = False,
                      writes: bool = True) -> list[ClimbNode]:
        """THE climb from storage `key` a write (or a returned reference)
        reaches to every storage it lands in: through a loop or
        comprehension binding to what it iterates (its `LoopSources`, with
        the binding site each root resolved to where the source was read),
        and -- with `borrows` -- through binding provenance and the borrow
        tracker (`proven_only` leaves assumed loans out). A member path
        climbs to its root when the MARK crosses members at all (`members`;
        None: only a `through_field` write) and the entrance that handed the
        path out says a write through it writes the root
        (`member_holds_root`, carried as `SitedKey.holds`). A loop
        binding that is itself a handle is written only through its
        referent, which is not the iterable's storage. The climb stops at
        the receiver (`self_is_root`: at any `self`). A loop binding with
        no proven loan climbs to its iterable's holder roots (`fallback`,
        `LoopSources.reach`), else to nothing. A handle loan is crossed
        once the climb is past the name written, or from the start with
        `handles` (a callee's write through an argument), each node past
        one marked `handle`. A write (`writes`) does not reach a name
        through a loan that writes nothing of it (`LoanInfo.holds_root`); a
        returned reference still lends it.

        `key` is a name, or a member path as a `SitedKey` carrying its
        fact; a bare name's binding is resolved here.

        Every node passed is returned, the start included: a mark reads the
        parameters, the receiver and the loop bindings off the one walk."""
        out: list[ClimbNode] = []
        # Two holders can borrow from each other (`q = p` then `p = (b,
        # q[1])`), so the climb can come back to a name it left.
        seen: set[tuple[StorageKey, bool, bool, int, bool, bool]] = set()
        fn = self.func
        crosses = through_field if members is None else members

        def visit(key: StorageKey, site: object, through_field: bool,
                  via_element: bool, holds: bool | None, loop_elem: bool,
                  handle: bool) -> None:
            # `site` is the binding the key's ROOT name names: a member
            # path hands it on to its root.
            name = key.as_name()
            mark = (key, through_field, via_element, id(site), loop_elem,
                    handle)
            if mark in seen:
                return
            seen.add(mark)
            if name is None:
                out.append(ClimbNode(key, None, through_field, via_element,
                                     loop_elem, handle))
                if crosses and self._member_holds(key, holds, writes):
                    visit(key.root_key, site, through_field, True, True,
                          loop_elem, handle)
                return
            if writes and holds is False:
                return
            out.append(ClimbNode(key, site, through_field, via_element,
                                 loop_elem, handle))
            if name == "self" and (self_is_root
                                   or self.self_site_is_receiver(site)):
                return
            srcs = (self.loop_var_iterable.get(site)
                    if site is not None else None)
            loop_type = (fn.current_scope.bound_type(name)
                         if fn.current_scope else None)
            if srcs is not None and not is_indirection_type(loop_type):
                for src in _slot_sources(site, name, srcs, fallback):
                    # A field-path source ("c.items") climbs to its owning
                    # name, unless the field only points at what it
                    # iterates.
                    if self._member_holds(src.key, src.holds, writes):
                        visit(src.key.root_key, src.site, through_field, True,
                              True, True, handle)
            if not borrows:
                return
            # A source is the binding its name named where the borrow was
            # taken, never what the name resolves to here.
            for src in fn.bp_borrow_source_roots(name):
                visit(src.key, src.site, through_field, True, src.holds,
                      loop_elem, handle)
            # Every reachable root, not just the first: a re-seated binding
            # holds one loan per source and the write reaches whichever is
            # live.
            # Past an element (a loop binding over the handle), what the
            # handle points at is what the element is, so crossing it there
            # lends nothing.
            for src in fn.borrow_tracker.sited_storage_through_borrows(
                    name, proven_only=proven_only,
                    cross_handles=proven_only or via_element or handles):
                visit(src.key, src.site, through_field, True, src.holds,
                      loop_elem,
                      handle or (src.via_handle and not via_element))

        if isinstance(key, SitedKey):
            start = key
        else:
            assert not key.members, (
                f"a member path climbs from a SitedKey carrying its fact: {key}")
            start = SitedKey(key, self.binding_site(key.root))
        visit(start.key, start.site, through_field, via_element, start.holds,
              False, False)
        return out

    def _member_holds(self, key: StorageKey, holds: bool | None,
                      writes: bool) -> bool:
        """Whether the climb goes on from member path `key` to its root.
        A write does when a write through the path writes the root: the
        entrance's answer (`holds`), or for one it left undecided the
        declared type of the root's binding here (`key_holds_root`). A
        borrow or a returned reference reaches the root through any member
        but a handle field, whatever a write through it would do (a
        readonly getter still hands out the root's storage)."""
        if not key.members:
            return True
        if writes and holds is not None:
            return holds
        return key_holds_root(self.registry, self.declared_type(key.root),
                              key.members, writes=writes)

    def declared_type(self, name: str) -> 'TpyType | None':
        """The type the current scope's binding of `name` declares."""
        scope = self.func.current_scope
        return scope.bound_type(name) if scope is not None else None

    def sited_here(self, key: StorageKey) -> SitedKey:
        """`key` with the binding its root names here and, for a member
        path, whether a write through it writes the root, asked of the
        root's type here (a narrowed one included)."""
        holds = (key_holds_root(self.registry, self.root_type_here(key.root),
                                key.members)
                 if key.members else None)
        return SitedKey(key, self.binding_site(key.root), holds)

    def root_type_here(self, name: str) -> 'TpyType | None':
        """The type `name` has at this point: its narrowed type, else its
        binding's."""
        narrowed = self.func.narrowed_types.get(name)
        return narrowed if narrowed is not None else self.declared_type(name)

    def is_param_node(self, node: ClimbNode) -> bool:
        """Whether a climb node is one of this body's (not rebound)
        parameters, not a binding site shadowing one."""
        name = node.key.as_name()
        return (name is not None and node.site is None
                and self.is_unrebound_param(name))

    def is_unrebound_param(self, name: str) -> bool:
        """Whether `name` is one of this body's parameters, never rebound
        in it."""
        return (name in self.func.current_param_names
                and name not in self.func.current_rebound_params)

    def mark_binding_written(self, key: StorageKey | SitedKey) -> None:
        """Every loop or comprehension binding a write of `key` reaches is
        written, so it cannot bind const (`resolve_loop_bindings`)."""
        # A member path a binding lends (`sh = d.shelf`) is written through
        # its root, whatever kind of write reached it.
        for node in self.storage_climb(key, members=True):
            if is_loop_site(node.site):
                self.binding_writes.append(node.site)

    def write_reach(self, start: str | SitedKey, *, stepped: bool = False,
                    handles: bool = False) -> 'WriteReach':
        """What a callee writing through argument (or receiver) `start`
        reaches -- the one climb (`storage_climb`) every call edge and
        receiver credit takes: the loop bindings it passes, and every
        parameter it reaches (the receiver at `self_receiver_index`), `start`
        itself included. A parameter reached through a member path or a
        borrow is written as it is; one reached through a loop binding is
        written through an ELEMENT step, so the callee's write is a write of
        its elements; one reached both ways is reached twice. In a nested
        def, the enclosing function's names reached instead (its captures,
        and `self` for its receiver), which `defer_nested_writes` replays
        onto it.

        `stepped`: `start` is already an element step away from the write
        (a nested def's capture reached through its own loop binding), so
        everything reached is. `handles`: the write is the callee's, which
        may run through a handle `start` holds (`it = iter(xs); f(it)`), so
        the climb crosses handle loans, and what it reaches only across one
        is `lent` (`MutationCallEdge.lent`). A `SitedKey` `start` names its
        binding too; a bare name is resolved here."""
        bindings: list[object] = []
        bindings_lent = True
        # (caller param or closure capture, element step) -> reached only
        # across a handle.
        params: dict[tuple[int, bool], bool] = {}
        captured: dict[tuple[str, bool, 'LambdaWrites | None'], bool] = {}
        fn = self.func
        idx = fn.current_param_name_to_idx
        for node in self.storage_climb(
                start if isinstance(start, SitedKey)
                else StorageKey.of_name(start), via_element=stepped,
                members=True, handles=handles):
            name = node.key.as_name()
            if name is not None:
                for lam in self.lambdas_capturing(name, node.site):
                    ckey = (name, stepped or node.loop_elem, lam)
                    captured[ckey] = captured.get(ckey, True) and node.handle
            if is_loop_site(node.site):
                if not any(b is node.site for b in bindings):
                    bindings.append(node.site)
                bindings_lent = bindings_lent and node.handle
                continue
            root = node.key.as_name()
            if root is None:
                continue
            elem = stepped or node.loop_elem
            if root == "self" and self.self_site_is_receiver(node.site):
                if fn.in_nested_def:
                    ckey = (root, elem, None)
                    captured[ckey] = captured.get(ckey, True) and node.handle
                    continue
                i = -1
            elif self.is_param_node(node):
                i = idx.get(root)
            else:
                if (fn.in_nested_def and node.site is None
                        and root != "self"
                        and root in fn.outer_scope_locals
                        and root not in fn.local_names):
                    ckey = (root, elem, None)
                    captured[ckey] = captured.get(ckey, True) and node.handle
                continue
            if i is not None:
                params[(i, elem)] = params.get((i, elem), True) and node.handle
        return WriteReach(
            tuple(bindings),
            tuple((i, elem, lent) for (i, elem), lent in params.items()),
            tuple((name, elem, lent, lam)
                  for (name, elem, lam), lent in captured.items()),
            bool(bindings) and bindings_lent)

    def lambdas_capturing(self, name: str, site: object
                          ) -> list[LambdaWrites]:
        """The lambdas being analyzed whose capture storage `name`, bound
        at `site`, is (`LambdaWrites`)."""
        return [lam for lam in self.lambda_writes
                if lam.captures_node(name, site)]

    def note_closure_mark(self, mark: NestedMutationMark,
                          site: object) -> None:
        """File a mutation mark made here into the write record of each
        closure around it: the nested def being analyzed (every mark, its
        replay keeps the outer names) and each lambda whose capture the
        marked storage, its root bound at `site`, is."""
        if self.func.in_nested_def:
            self.func.nested_mutation_marks.append(mark)
        for lam in self.lambdas_capturing(mark.key.root, site):
            lam.marks.append(mark)

    def defer_nested_writes(self, callee: FunctionInfo, slot: int,
                            names: 'Iterable[CapturedWrite]',
                            writes: 'CallArgWrites | None', *,
                            lent: bool = False,
                            arg: 'TpyExpr | None' = None) -> None:
        """Inside a closure: the captures `names` (`write_reach`'s, each
        with whether it was reached through an element step and only
        across a handle, and the closure it is a capture of; `lent`: the
        argument is a handle over all of them) are written if `callee`
        writes through its slot `slot` as the call's record `writes`
        answers -- in a nested def's record replayed onto the enclosing
        function as a call edge (`_analyze_nested_def`), in a lambda's read
        by the Sync check. `write_reach` captures `self` only as the
        receiver. `arg`: the argument the call passes at the slot."""
        named = peel_coerce(arg) if arg is not None else None
        for name, elem, crossed, lam in names:
            mark = NestedMutationMark(
                StorageKey.of_name(name), through_field=False,
                structural=False, via_element=elem,
                receiver=name == "self",
                callee=callee.root, slot=slot, lent=lent or crossed,
                writes=writes,
                whole=(not (elem or lent or crossed)
                       and isinstance(named, TpyName)
                       and named.name == name))
            (lam.marks if lam is not None
             else self.func.nested_mutation_marks).append(mark)

    def read_binding(self, name: str) -> 'NameBinding | None':
        """The namespace binding a read of `name` here resolves to, in the
        order `_analyze_name` takes; None when a comprehension clause binds
        it, or nothing does."""
        return (None if self.comp_binding(name) is not None
                else self.bound_name(name))

    def type_param_levels(self, parent: Namespace, *decls: object
                          ) -> Namespace:
        """`parent` under one level per declaration of `decls` (a class,
        a function; None skipped) binding its type parameters: the levels a
        body's root namespace hangs under, between the body and the scope
        enclosing its declaration."""
        ns = parent
        for decl in decls:
            scope = visible_type_params(decl)
            if not scope:
                continue
            bounds = decl.type_param_bounds or {}
            ns = Namespace(parent=ns, type_params_of=decl)
            for name, kind in scope.items():
                ns.bind(NameBinding(
                    kind=BindingKind.TYPE_PARAM, name=name,
                    type=TypeParamRef(name, bound=bounds.get(name),
                                      kind=kind)))
        return ns

    def refuse_type_param(self, name: str, why: str, node: 'TpyStmt') -> None:
        """Refuse `node` naming `name` where a lookup of it here reaches a
        type parameter, `why` saying what the position needs."""
        ns = self.func.current_ns
        found, owner = ns.lookup_owned(name) if ns else (None, None)
        if type_param_kind(found) is not None and owner is not None:
            raise self.error(type_param_here(
                name, owner.type_params_of.name, why), node)

    def record_read_binding(self, expr: 'TpyName') -> None:
        """Record the binding `expr`, a name read resolved (and, for a
        pending loop variable, promoted) here, reads: the one writer of
        `read_bindings` for a name read."""
        self.read_bindings[expr] = resolve_read(self, expr.name)

    def comp_binding(self, name: str) -> CompTarget | None:
        """The comprehension clause a read of `name` here resolves to, or
        None when it resolves to anything else (a lambda parameter, a
        binding of the function body)."""
        if not self.in_comprehension:
            return None
        scope = self.func.current_scope
        while scope is not None and name not in scope.bindings:
            scope = scope.parent
        if scope is None or not scope.expression:
            return None
        return next((t for t in reversed(self.func.comp_targets)
                     if t.name == name and t.depth == scope.depth), None)

    def mark_loop_var_consumed(self, name: str) -> None:
        """Mark a for-each loop variable as moved out into owned storage
        (`claim_loop_var_move`).

        This triggers auto-consuming iteration when the container is at last
        use, so elements are moved instead of copied.
        """
        self.assert_slot_effect("a loop variable's consumption")
        if name in self.func.loop_vars:
            self.func.consumed_loop_vars.add(name)

    def resolve_name(self, name: str, node: 'TpyExpr | TpyStmt | None', *,
                     verb: str = "read") -> 'NameBinding | None':
        """THE active read of `name` here: the binding it resolves to, None
        when nothing binds it.

        A comprehension's, a lambda's or a type parameter's binding answers
        first; a TYPE type parameter has no value. A name
        local to the function that no binding reaches (`Blocked`) is a
        loop-bound local read after its loop, which the read promotes, or
        CPython's UnboundLocalError, diagnosed here; so is a binding the
        walk reached that is not assigned on every path to the read.
        `verb` says what the statement does to the name ("modified" for an
        augmented assignment, "deleted" for `del`)."""
        binding = self._resolve(name, node, verb)[0]
        if type_param_kind(binding) is TypeParamKind.TYPE:
            raise self.error(type_param_here(name, None, ", not a value"), node)
        return binding

    def callee_binding(self, expr: 'TpyCall', query: bool = False
                       ) -> 'NameBinding | None':
        """What a call's callee name binds: for a filled parameter
        default's constructor, where the default is written
        (`DefaultReferent.ctor`), else the name here -- the read
        (`resolve_name`, which diagnoses a local of the function no binding
        reaches) or, with `query`, the side-effect-free `bound_name`."""
        assert isinstance(expr.func, TpyName)
        ref = expr.func.default_referent
        if ref is not None:
            return ref.ctor
        if query:
            return self.bound_name(expr.func_name)
        return self.resolve_name(expr.func_name, expr)

    def bound_name(self, name: str) -> 'NameBinding | None':
        """The namespace binding a read of `name` here reaches, without the
        read's diagnostics, loop-variable promotion or constant-read check.
        None when nothing binds it and for any `Blocked` name, a promoted
        loop local included."""
        found, _ = self._lookup_binding(name)
        return found if isinstance(found, NameBinding) else None

    def _lookup_binding(self, name: str
                        ) -> 'tuple[NameBinding | Blocked | None, Namespace | None]':
        """The lookup `_resolve` reads `name` by: the innermost namespace
        binding and the level holding it, else, outside every namespace, a
        local of the function no binding reaches (`Blocked`)."""
        ns = self.func.current_ns
        if ns is not None:
            return ns.lookup_owned(name)
        scope = self.func.current_scope
        looked = scope.lookup(name) if scope is not None else None
        return (looked if isinstance(looked, Blocked) else None), None

    def _resolve(self, name: str, node: 'TpyExpr | TpyStmt | None',
                 verb: str) -> 'tuple[NameBinding | None, Namespace | None]':
        """`resolve_name`, with the namespace level holding the binding."""
        fs = self.func
        found, owner = self._lookup_binding(name)
        if self.comp_binding(name) is not None:
            return (found if isinstance(found, NameBinding) else None), owner
        kind = type_param_kind(found)
        if kind is not None:
            assert isinstance(found, NameBinding) and owner is not None
            return found, owner
        # The emitted lambda cannot name itself, whatever an enclosing scope
        # binds under the name.
        if (fs.in_nested_def and name == fs.nested_def_name
                and name not in fs.local_names
                and self._level_of(owner) != "own"):
            raise self.error(
                f"Recursive nested functions are not supported. "
                f"'{name}' cannot call itself", node)
        if isinstance(found, Blocked):
            scope = fs.current_scope
            if scope is None or scope.bound_type(name) is None:
                self._resolve_blocked(found, node, verb)
            # A loop-bound local read after its loop is bound in the scope
            # alone (the namespace levels hold the resumable frame's
            # members, which a promotion must not add to): its binding is
            # the scope's, at the level of the root that stopped the walk (an
            # enclosing function's, for a nested def's read).
            owner = found.root if isinstance(found.root, Namespace) else fs.own_ns
            found = NameBinding(kind=BindingKind.VARIABLE, name=name,
                                type=fs.current_scope.bound_type(name))
        if found is not None:
            self._check_binding_reaches(name, found, owner, node)
        if fs.constant_reads is not None:
            self.check_constant_read(fs.constant_reads, name, found, owner,
                                     node)
        return found, owner

    @contextmanager
    def constant_reads(self, kind: ConstantKind, init: 'TpyExpr', *,
                       label: str, where: 'TpyStmt | SourceLocation',
                       scope_record: str | None = None
                       ) -> Iterator[ConstantReads]:
        """Analyze constant initializer `init` of a `kind` constant declared
        at `where` (labelled `label` in a refusal; in the body of class
        `scope_record`): every read is admitted or refused where it resolves
        (`check_constant_read`), and the reads come back. The first refusal
        stands, even when an overload trial caught it or a later error
        pre-empted it."""
        at = where if isinstance(where, SourceLocation) else where.loc
        kinds = (frozenset((ConstantKind.FINAL,))
                 if kind is ConstantKind.FINAL
                 else frozenset((ConstantKind.FINAL, ConstantKind.CLASS_VAR)))
        reads = ConstantReads(kinds, at, self.func.current_ns, scope_record,
                              init, label, where)
        outer = self.func.constant_reads
        self.func.constant_reads = reads
        try:
            yield reads
        except SemanticError:
            if reads.refusal is not None:
                raise reads.refusal from None
            raise
        finally:
            self.func.constant_reads = outer
        if reads.refusal is not None:
            raise reads.refusal

    def check_constant_read(self, reads: ConstantReads, name: str,
                            found: 'NameBinding | None',
                            owner: 'Namespace | None',
                            node: 'TpyExpr | TpyStmt | None') -> None:
        """Admit or refuse a read of `name` in constant initializer `reads`,
        resolved to `found` at namespace level `owner`: a binding of the
        initializer's own (below its root) and a callee, class or module
        pass when the module binds the name to it where the constant runs
        (`check_head_binding`); a value is admitted only as a constant
        `reads` admits -- a class body's field, method or native constant
        never is (`NameBinding.class_body`); a module name not bound yet
        holds no constant. A class constant's
        read of a module constant is stamped with it
        (`DefaultReferent.module_var`)."""
        if not reads.holds(owner):
            return
        if found is None:
            if name in self.module_bound_names:
                self.refuse_constant_read(
                    reads, name, node,
                    unbound=self._first_binds_later_final(name, reads.at))
            return
        if found.kind not in (BindingKind.VARIABLE, BindingKind.BUILTIN):
            if owner is self.global_ns or owner is self.builtins_ns:
                self.check_head_binding(reads, name, found,
                                        owner is self.global_ns)
            return
        if not reads.admits(found.constant):
            later = (owner is self.global_ns and found.import_source is None
                     and found.constant is not None
                     and found.constant.kind in reads.kinds
                     and not binds_before(found.constant.loc, reads.at))
            self.refuse_constant_read(reads, name, node, found,
                                      unbound=later)
        if (owner is self.global_ns and found.constant is not None
                and (found.import_source is not None
                     or found.constant.loc is not None)):
            self.check_head_binding(reads, name, found, True)
        if found.constant is not None and found.constant.runtime:
            reads.runtime_reads.add(node)
        if (reads.scope_record is not None and owner is self.global_ns
                and isinstance(node, TpyName)):
            # A class body's C++ scope finds an inherited, enclosing or
            # later member of the same name before the module's constant.
            node.default_referent = DefaultReferent(
                module_var=(self.cpp_module_name, name))

    @property
    def rebound_globals(self) -> dict[str, str]:
        assert self._rebound_globals is not None, (
            f"rebound globals of '{self.module_name}' read before they are "
            f"decided")
        return self._rebound_globals

    def publish_rebound_globals(self, rebound: dict[str, str]) -> None:
        assert self._rebound_globals is None, (
            f"rebound globals of '{self.module_name}' decided twice")
        self._rebound_globals = rebound

    @property
    def header_genexpr(self) -> bool:
        assert self._header_genexpr is not None, (
            f"header genexpr of '{self.module_name}' read before it is "
            f"decided")
        return self._header_genexpr

    def publish_header_genexpr(self, value: bool) -> None:
        assert self._header_genexpr is None, (
            f"header genexpr of '{self.module_name}' decided twice")
        self._header_genexpr = value

    def check_constant_heads_not_rebound(self) -> None:
        """The rebind leg of `check_head_binding`, once `rebound_globals` is
        decided: a head some function rebinds through `global` (a macro may
        have added that function's write) is refused."""
        pending = self._heads_to_check_for_rebind
        assert pending is not None, self.module_name
        self._heads_to_check_for_rebind = None
        for reads, name, prefix, runs in pending:
            self._check_head_not_rebound(reads, name, prefix, runs)

    def _check_head_not_rebound(self, reads: ConstantReads, name: str,
                                prefix: str, runs: str) -> None:
        writer = self.rebound_globals.get(name)
        if writer is not None:
            self._refuse_head(reads, (
                f"{prefix}; '{name}' may be rebound before {runs} "
                f"by function '{writer}' through 'global'"))

    def check_head_binding(self, reads: ConstantReads, name: str,
                           found: NameBinding, module_level: bool, *,
                           prefix: str | None = None,
                           runs: str = "this constant",
                           late_note: str = "") -> None:
        """Refuse constant initializer `reads` when the module binding of
        its head `name` in force where the constant runs, by source order,
        is not `found`, the one TPy resolved (`module_level`: in the
        module's namespace, else a builtin): CPython reads that other
        binding there, or none (NameError). A binding inside a block or a
        function's `global` write counts as a rebinding. A default's
        names, which CPython reads at its `def`, are checked alike:
        `prefix`, `runs` (what runs there) and `late_note` word its
        refusal."""
        order = self.module_bindings
        assert order is not None
        k = order.statement_at(reads.at) if reads.at is not None else None
        # A default is evaluated where its def runs, whose body does not.
        if k is None or not (prefix is not None or order.runs_at_import(k)):
            return
        if prefix is None:
            prefix = (f"{reads.label} requires a compile-time constant "
                      f"initializer")
        # A constant or default typed before the close (not one in a block
        # of module statements, typed with them) waits for the rebound
        # globals.
        pending = self._heads_to_check_for_rebind
        if pending is not None:
            pending.append((reads, name, prefix, runs))
        else:
            self._check_head_not_rebound(reads, name, prefix, runs)
        # What CPython reads there: the latest binding a simple statement
        # made, unless a block may have rebound the name since.
        current: RunBinding | None = None
        block: RunBinding | None = None
        late: RunBinding | None = None
        # A module Final declared in this constant's own block, before it
        # (`ConstantReads.admits`): that declaration is the binding read,
        # whatever bound the name earlier.
        own_block = (found.import_source is None
                     and found.constant is not None
                     and found.constant.loc is not None
                     and order.statement_at(found.constant.loc) == k)
        for b in order.of(name):
            if b.kind is RunBindingKind.STAR and not self._star_binds(
                    b, name, found):
                continue
            if own_block and (b.index < k
                              or (b.index == k and not b.certain)):
                continue
            if b.index > k or (b.index == k and b.certain):
                late = late or b
            elif b.certain:
                current = b
            elif block is None:
                block = b
        if current is not None and not self._binding_is(current, found):
            target = current.target
            what = (f"the {current.kind.value} on line {current.line}"
                    if target is None
                    else f"the import of module '{target.module}' on line "
                         f"{current.line}"
                    if target.name is None
                    else f"the import of '{target.module}.{target.name}' on "
                         f"line {current.line}")
            self._refuse_head(reads, (
                f"{prefix}; '{name}' is bound by {what} before {runs}"))
        if block is not None:
            # A simple statement is uncertain only through a skipped walrus.
            where = (f"the assignment on line {block.line}"
                     if block.node is not None and not block.node.sub_bodies()
                     else f"the block on line {block.stmt.line}")
            self._refuse_head(reads, (
                f"{prefix}; '{name}' may be rebound before {runs} "
                f"by {where}"))
        if current is None and late is not None and module_level:
            verb = ("imported" if late.kind in (RunBindingKind.IMPORT,
                                                RunBindingKind.STAR)
                    else f"bound by the {late.kind.value}")
            self._refuse_head(reads, (
                f"{prefix}; '{name}' is {verb} only after {runs}, "
                f"on line {late.line}{late_note}"))

    def _star_binds(self, star: RunBinding, name: str,
                    found: NameBinding) -> bool:
        """Whether star import `star` binds `name` to `found`: TPy's star
        bucket of its module holds the name."""
        assert star.target is not None
        module = star.target.module
        if found.import_source is None:
            return False
        if found.import_source[0] == module:
            return True
        bucket = self.imports.get(module)
        return (isinstance(bucket, set)
                and any(local == name for _original, local in bucket))

    def _binding_is(self, binding: RunBinding, found: NameBinding) -> bool:
        """Whether module binding `binding` binds its name to `found`."""
        if binding.kind is RunBindingKind.STAR:
            return True
        if binding.kind is RunBindingKind.DEFINITION:
            return (found.import_source is None
                    and found.kind in (BindingKind.FUNCTION,
                                       BindingKind.RECORD, BindingKind.ENUM))
        if binding.kind is RunBindingKind.ASSIGNMENT:
            # The module's own constant, by the declaration sema bound.
            constant = found.constant
            return (found.import_source is None and constant is not None
                    and binding.node is not None
                    and binding.node.loc == constant.loc)
        if binding.kind is not RunBindingKind.IMPORT:
            return False
        target = binding.target
        assert target is not None
        if found.kind is BindingKind.MODULE:
            module = (found.import_source[0] if found.import_source
                      else found.name)
            spelled = (target.module if target.name is None
                       else f"{target.module}.{target.name}")
            return module == spelled
        if found.import_source is None or target.name is None:
            return False
        # A re-export of one definition is the same binding.
        return (resolve_definer(self.registry, target.module, target.name)
                == resolve_definer(self.registry, *found.import_source))

    def refuse_constant_call(self, callee: 'FunctionInfo') -> None:
        """A constant initializer or a default may not call a user function
        declared to return an Iterator: whether the callee builds a
        generator frame is a fact of its expanded body, which the
        `expanded` seal decides only after the constants and defaults are
        typed. Refused with the initializer's own refusal by the
        declaration alone, so a local and an imported callee are refused
        alike."""
        if not (callee.runs_user_body
                and admits_generator_return(callee.root.return_type)):
            return
        reads = self.func.constant_reads
        if reads is not None:
            self._refuse_head(reads, nonconstant_message(
                reads.label, None, whole=True, imported_from=None))
        if self.func.default_call_refusal is not None:
            raise self.func.default_call_refusal

    def _refuse_head(self, reads: ConstantReads, message: str) -> NoReturn:
        err = self.error_at(message, reads.where)
        if reads.refusal is None:
            reads.refusal = err
        raise err

    def _first_binds_later_final(self, name: str,
                                 at: SourceLocation) -> bool:
        """Whether the module's first binding of `name` is a `Final`
        declared after `at`, which a constant initializer there cannot
        read yet."""
        assert self.module_bindings is not None
        bindings = self.module_bindings.of(name)
        first = bindings[0].node if bindings else None
        return (isinstance(first, TpyVarDecl)
                and isinstance(first.type, FinalType)
                and not binds_before(first.loc, at))

    def refuse_constant_read(self, reads: ConstantReads, name: str | None,
                             node: 'TpyExpr | TpyStmt | None',
                             found: 'NameBinding | None' = None,
                             *, unbound: bool = False) -> NoReturn:
        """Refuse constant initializer `reads` at its read `node` of `name`
        (None for a member read), which resolved to `found` (`unbound`: a
        constant the module declares only after this one); the first
        refusal is recorded (`constant_reads`)."""
        source = found.import_source if found is not None else None
        # Named by the module defining it, past any re-export.
        definer = (resolve_definer(self.registry, *source,
                                   SymbolKind.VARIABLE)[0]
                   if source is not None else None)
        body = found.class_body if found is not None else None
        native = (found is not None and found.constant is not None
                  and found.constant.kind is ConstantKind.NATIVE)
        err = self.error_at(nonconstant_message(
            reads.label, name, whole=node is reads.init and not native,
            imported_from=definer, native=native, unbound=unbound) + (
                body_binding_note(name, body, before="the initializer")
                if name is not None and body is not BodyBinding.FINAL_CONSTANT
                else ""), reads.where)
        if reads.refusal is None:
            reads.refusal = err
        raise err

    def _level_of(self, owner: 'Namespace | None') -> str:
        """Whose binding a namespace level holds: "own" (this function's
        body, its comprehension and lambda levels included), "enclosing"
        (the function a nested def is written in), "type_param" (a
        generic's type parameters) or "module" (the module, its macros, the
        builtins -- or nothing)."""
        if (owner is None or owner is self.global_ns
                or owner is self.builtins_ns or owner is self.macro_ns):
            return "module"
        if owner.type_params_of is not None:
            return "type_param"
        ns = self.func.current_ns
        root = self.func.own_ns
        while ns is not None:
            if ns is owner:
                return "own"
            if ns is root:
                break
            ns = ns.parent
        return "enclosing"

    def _resolve_blocked(self, blocked: Blocked,
                         node: 'TpyExpr | TpyStmt | None',
                         verb: str) -> None:
        """Promote the loop-bound local `blocked` stopped at, or diagnose."""
        name = blocked.name
        fs = self.func
        own = (blocked.root is fs.own_ns
               or blocked.root is self._function_root_scope())
        reach = (self.def_reach(name)
                 if own and name in fs.nested_def_nodes else Reach())
        if reach.dead is not None:
            raise self.error(self._block_dead_message(name, reach), node)
        if (own and self.promote_pending_loop_var is not None
                and self.promote_pending_loop_var(name, node)):
            return
        loc = blocked.first_bind_loc
        line = loc.line if loc is not None else None
        on_line = f" on line {line}" if line is not None else ""
        inner = fs.nested_def_name or getattr(fs.current_function, "name", "")
        if not own and name in fs.enclosing_loop_bound_lines:
            loop_line = fs.enclosing_loop_bound_lines[name]
            at = f" on line {loop_line}" if loop_line is not None else ""
            raise self.error(
                f"'{name}' is read by nested function '{inner}' after the "
                f"loop that binds it{at}; TPy does not yet support "
                f"reading a name bound in a loop from a nested function "
                f"defined after that loop", node)
        read_loc = getattr(node, "loc", None)
        # A binding the walk already passed did not reach this read (another
        # branch, a handler's capture, a `del`): Python's UnboundLocalError,
        # whatever an outer scope binds.
        if (line is not None and read_loc is not None
                and line < read_loc.line):
            raise self.error(not_assigned_message(name), node)
        if not own:
            outer = self.enclosing_function()
            raise self.error(
                f"'{name}' is read by nested function '{inner}' before "
                f"'{outer.name if outer is not None else ''}' binds it"
                f"{on_line}", node)
        outer_word = self._outer_binding_word(blocked)
        if outer_word is None:
            raise self.error(not_assigned_message(name), node)
        noun = {"read": "read", "modified": "modification",
                "deleted": "deletion"}[verb]
        raise self.error(
            f"'{name}' is {verb} before it is bound{on_line}: a name bound "
            f"anywhere in a function is local to the whole function, so this "
            f"{noun} does not see {outer_word}; rename one of them", node)

    def _function_root_scope(self) -> 'Scope | None':
        scope = self.func.current_scope
        while scope is not None and scope.barrier is None:
            scope = scope.parent
        return scope

    def _outer_binding_word(self, blocked: Blocked) -> str | None:
        """How the diagnostic names what `blocked`'s name would have read
        past the barrier (`Blocked.shadowed`): a builtin, the module's
        binding, an enclosing function's local; None when nothing outer
        binds it."""
        name = blocked.name
        owner = blocked.shadowed_owner
        if blocked.shadowed is None or owner is None:
            return None
        if owner is self.builtins_ns:
            return f"the builtin '{name}'"
        if owner.type_params_of is not None:
            return (f"the type parameter '{name}' of "
                    f"'{owner.type_params_of.name}'")
        outer = self.enclosing_function()
        if self._level_of(owner) == "module" or outer is None:
            return f"the module's '{name}'"
        return f"the local '{name}' of '{outer.name}'"

    def _block_dead_message(self, name: str, reach: Reach) -> str:
        loc = self.func.local_names.get(name)
        if loc is None and reach.dead is not None:
            loc = reach.dead.loc
        block = reach.dead_block
        where = f" defined on line {loc.line}" if loc is not None else ""
        return (f"'{name}' is not readable after {block}: the nested "
                f"function '{name}'{where} is bound inside that "
                f"block and does "
                f"not outlive it, and a nested 'def' makes its name a local "
                f"of the whole enclosing scope, so this read cannot reach an "
                f"outer '{name}' -- move the 'def' above the block, or "
                f"rename it")

    def check_assigned(self, name: str,
                       node: 'TpyExpr | TpyStmt | None') -> None:
        """THE definite-assignment check of a read of local `name`."""
        fs = self.func
        if (not fs.init_terminated
                and fs.var_scope_depth.get(name, 0) >= 1
                and name not in fs.definitely_assigned):
            raise self.error(not_assigned_message(name), node)

    def _check_binding_reaches(self, name: str, binding: NameBinding,
                               owner: 'Namespace | None',
                               node: 'TpyExpr | TpyStmt | None') -> None:
        """A binding of `name` the walk reached on some paths only: a
        variable not definitely assigned here, a nested def bound in a
        branch or in a block it does not outlive, an enclosing function's
        local not definitely assigned where the nested def is written."""
        fs = self.func
        level = self._level_of(owner)
        # A `nonlocal` name the def site does not see assigned reads only
        # after this body assigns it.
        if (name in fs.current_nonlocal_names
                and name not in fs.outer_assigned_locals
                and name not in fs.definitely_assigned):
            raise self.error(not_assigned_message(name), node)
        # A binding with no storage of its own (`cls`, the record) cannot be
        # deleted or rebound, so it reaches every read.
        if (level == "enclosing" and name not in fs.outer_assigned_locals
                and name not in fs.current_nonlocal_names
                and not binding.is_sema_alias):
            raise self.error(not_assigned_message(name), node)
        if binding.kind == BindingKind.VARIABLE:
            self.check_assigned(name, node)
            return
        if binding.kind != BindingKind.FUNCTION or level == "module":
            return
        reach = self.def_reach(name, enclosing=level != "own")
        if reach.dead is not None:
            raise self.error(self._block_dead_message(name, reach), node)
        if level == "own" and name not in fs.definitely_assigned:
            raise self.error(not_assigned_message(name), node)

    def local_names_for(self, func: 'TpyFunction'
                        ) -> 'dict[str, SourceLocation | None]':
        """The names `func`'s body binds, with its parameters as declared and
        its receiver (`local_names_of`), computed once: a nested def's free
        names read them at the `def`, and its body analysis takes out the
        enclosing scope's names (`FunctionTrackingState.local_names`)."""
        found = self.function_local_names.get(func)
        if found is None:
            params = [p for p, _ in func.params]
            if func.receiver_name is not None:
                params.append(func.receiver_name)
            found = local_names_of(func.body, params)
            self.function_local_names[func] = found
        return found

    def calls_builtin(self, expr: object, name: str) -> bool:
        """Whether `expr` is a call of builtin `name` (`range`, `len`) a
        special-cased arm may take as such: the call's analysis recorded
        that its callee resolves to the builtins module's `name`, whatever
        it is spelled (`record_builtin_callee`). A method call is recorded
        only when it calls a module's function; any other is no builtin."""
        if not isinstance(expr, (TpyCall, TpyMethodCall)):
            return False
        recorded = self.recorded_builtin_callee(expr)
        if recorded is None:
            assert (isinstance(expr, TpyMethodCall)
                    or get_current_compiler() is None), (
                f"builtin-callee verdict asked before the call on line "
                f"{expr.loc.line if expr.loc else '?'} was analyzed")
            return False
        return recorded == name

    def record_builtin_callee(self, expr: 'TpyCall | TpyMethodCall',
                              target: str) -> str:
        """Record `target`, the builtin `expr`'s callee resolves to
        (`builtin_target`; "" for none), in `Compiler.builtin_callees`, the
        one table sema and the lowering read it from; returns it."""
        compiler = get_current_compiler()
        if compiler is not None:
            compiler.builtin_callees[expr] = target
        return target

    def recorded_builtin_callee(self, expr: object) -> 'str | None':
        """The verdict `record_builtin_callee` recorded for `expr`, None
        when its analysis recorded none."""
        compiler = get_current_compiler()
        return (compiler.builtin_callees.get(expr)
                if compiler is not None else None)

    def builtin_callee(self, name: str,
                       loc: 'SourceLocation | None') -> TpyName:
        """A callee naming builtin `name` itself, dispatched on the builtins
        scope's binding of it (`DefaultReferent.ctor`) under a spelling no
        scope can bind: a call built for a builtin already resolved."""
        assert self.builtins_ns is not None
        binding = self.builtins_ns.lookup_local(name)
        assert binding is not None, f"no builtin '{name}'"
        return bound_callee(binding, f"builtins.{name}", loc)

    def builtin_target(self, binding: object) -> str:
        """The builtins module's name `binding` resolves to, "" for none:
        the builtins scope's import of a builtin, or the function or class
        an import or a definition binds (`builtin_target_of`); an import of
        a name its module itself imports resolves to where it is defined
        (`resolve_definer`)."""
        if not isinstance(binding, NameBinding):
            return ""
        if binding.kind == BindingKind.IMPORTED_NAME:
            source = binding.import_source
            if source is None:
                return ""
            if source[0] == "builtins":
                return source[1]
            infos = self.function_infos_of_binding(binding)
            if infos:
                return self.builtin_target_of(infos)
            return self.module_member_builtin(*resolve_definer(
                self.registry, *source, SymbolKind.RECORD))
        if binding.kind == BindingKind.FUNCTION:
            return self.builtin_target_of(
                self.function_infos_of_binding(binding))
        if binding.kind == BindingKind.RECORD:
            return self.builtin_target_of(binding.record_info)
        return ""

    def module_member_builtin(self, module: str, name: str) -> str:
        """The builtins module's name for module `module`'s function or
        class `name` (`builtin_target_of`), "" for none."""
        info = self.registry.get_module(module)
        if info is None:
            return ""
        return self.builtin_target_of((info.functions or {}).get(name)
                                      or (info.records or {}).get(name))

    def module_functions(self, module: str, name: str) -> list[FunctionInfo]:
        """The overloads of module `module`'s function `name`, [] for none."""
        info = self.registry.get_module(module)
        return list((info.functions or {}).get(name, [])) if info else []

    def function_infos_of_binding(self, binding: object
                                  ) -> list[FunctionInfo]:
        """The overloads of the free function `binding` names: a
        definition's, or an import's where its name is defined
        (`resolve_definer`); [] for any other binding."""
        if not isinstance(binding, NameBinding):
            return []
        if binding.kind == BindingKind.FUNCTION:
            return list(binding.func_infos or [])
        if (binding.kind == BindingKind.IMPORTED_NAME
                and binding.import_source is not None):
            return self.module_functions(*resolve_definer(
                self.registry, *binding.import_source, SymbolKind.FUNCTION))
        return []

    def call_takes_address(self, call: 'TpyCall | TpyMethodCall',
                           at: 'int | str') -> bool:
        """Whether `call`, read before the body is analyzed, may take its
        argument written at `at` (a position, or a keyword's name) by
        address: a function its callee names binds it at a `Ptr` parameter,
        or as an element of a `*args: Ptr` pack, that takes a value so
        (`@value_ptr_coercion`). Only a free function
        carries that, named by a definition, an import or a module
        (`m.f(x)`). A `*expr` among the arguments leaves every position
        open."""
        if isinstance(call.site, ResolverSite):
            # A resolver's operands are never taken by address: its commit
            # refuses a function that would take one.
            return False
        if isinstance(call, TpyMethodCall):
            module = self.module_named_by(call.obj)
            infos = (self.module_functions(module, call.method)
                     if module else [])
        elif is_bound_callee(call.func):
            infos = self.function_infos_of_binding(
                call.func.default_referent.ctor)
        else:
            name = call.maybe_func_name
            ns = self.func.current_ns
            infos = (self.function_infos_of_binding(ns.lookup(name))
                     if name is not None and ns is not None else [])
        return self.takes_address_in(infos, call, at)

    def takes_address_in(self, infos: 'list[FunctionInfo]',
                         call: 'TpyCall | TpyMethodCall',
                         at: 'int | str') -> bool:
        """Whether one of `infos` binds the argument of `call` written at
        `at` at a `Ptr` parameter that takes a value by address
        (`@value_ptr_coercion`), read from the call's shape alone."""
        infos = [fi for fi in infos if fi.value_ptr_coercion]
        if not infos:
            return False
        if any(isinstance(a, TpyStarUnpack) for a in call.args):
            return True
        src = CallSource((None,) * len(call.args),
                         tuple((k, None) for k in call.kwargs))
        for fi in infos:
            bound = bind(src, fi.params, fi.name)
            ty = (bound.param_type_at(at, fi.params)
                  if isinstance(bound, ArgBinding) else None)
            if ty is not None and isinstance(unwrap_ref_type(ty), PtrType):
                return True
        return False

    def builtin_target_of(self, target: object) -> str:
        """The builtins module's name for `target`, a resolved function's
        overloads or a class, "" for none: the object the builtins module
        exports (under any name it is imported as, its defining module the
        one builtins re-exports it from), or -- in the builtins module
        itself -- its own definition."""
        builtins = self.registry.get_module("builtins")
        if isinstance(target, list) and target:
            fi = target[0]
            exported = ((builtins.functions or {}).get(fi.name)
                        if builtins else None)
            if (exported and exported[0] is fi) or (
                    fi.qualified_name == f"builtins.{fi.name}"):
                return fi.name
        elif isinstance(target, RecordInfo):
            exported = ((builtins.records or {}).get(target.name)
                        if builtins else None)
            if (exported is target
                    or target.qualified_name() == f"builtins.{target.name}"):
                return target.name
        return ""

    def resolve_type_head(self, path: 'list[str]',
                          node: 'TpyExpr | TpyStmt | TpyExceptHandler | None',
                          *, type_param: bool = False
                          ) -> 'NameBinding | None':
        """The active read of `path`'s head name in a type position (a class
        pattern, an isinstance / try_parse / cast operand, an except
        clause), as `resolve_name`: the binding the position decides from.
        A binding of the function's own -- a value, a nested def, a loop
        variable -- names no type, nor does a module-level variable,
        function or module, defined here or imported; a class binding
        (`cls`) does. A module heading a dotted path (`m.C`) is the path's
        start, not the type. A type parameter is a static type only, which
        a `cast` (`type_param`) takes and a runtime class test does not."""
        name = path[0]
        binding, owner = self._resolve(name, node, "read")
        if binding is None or binding.kind in (BindingKind.RECORD,
                                               BindingKind.ENUM):
            return binding
        kind = type_param_kind(binding)
        if kind is TypeParamKind.INT:
            raise self.error(
                f"'{name}' is an integer type parameter here, not a type",
                node)
        if kind is not None:
            if type_param and len(path) == 1:
                return binding
            raise self.error(type_param_here(
                name, None, ", not a runtime class"), node)
        if self._level_of(owner) != "module":
            raise self.error(
                f"'{name}' is a local variable here, not a type", node)
        if owner is self.global_ns:
            what = self._non_type_kind(binding, name)
            if what is not None and not (len(path) > 1 and what == "module"):
                raise self.error(
                    f"'{name}' is a {what} here, not a type", node)
        return binding

    def type_ref_of_head(self, path: 'list[str]',
                         node: 'TpyExpr | TpyStmt | TpyExceptHandler | None',
                         *, type_param: bool = False
                         ) -> 'tuple[NameBinding | None, SymbolBinding | None]':
        """A type position's dotted `path`: the binding its head resolved
        to (`resolve_type_head`) and the class or enum the path names
        from it."""
        head = self.resolve_type_head(path, node, type_param=type_param)
        return head, self.type_ref_bound_path(head, path)

    def bound_alias(self, name: str) -> 'TypeAliasInfo | None':
        """The alias declaration the module-level name `name` binds: its
        TYPE_ALIAS attribute cell's (own, imported or re-exported)."""
        return cell_alias_decl(self.module_attributes.get(name)
                               if self.module_attributes else None)

    def type_operand_alias(self, path: 'list[str]', head: 'NameBinding | None'
                           ) -> 'TypeAliasInfo | None':
        """The alias a bare type operand (an isinstance type, a class
        pattern) names through the module's binding, own or imported, read
        before the builtin class or protocol of that spelling; None when a
        function-local binding or a non-alias definition holds the name."""
        if len(path) != 1:
            return None
        decl = self.bound_alias(path[0])
        if decl is None:
            return None
        if (head is None or head.kind == BindingKind.IMPORTED_NAME
                or self.builtin_target(head)):
            return decl
        return None

    _TYPE_SYMBOLS = (SymbolKind.RECORD, SymbolKind.ENUM, SymbolKind.TYPE_ALIAS,
                     SymbolKind.PROTOCOL_STATIC, SymbolKind.PROTOCOL_DYNAMIC)

    def _non_type_kind(self, binding: NameBinding, name: str) -> str | None:
        """How a module-level `binding` of `name` that names no type is
        described -- a variable, a function, a module, defined here or what
        an import resolves to (`lookup_imported`) -- or None when it is
        none of those."""
        kind = binding.kind
        if kind == BindingKind.IMPORTED_NAME:
            table = self.module_attributes
            if lookup_imported(table, name, SymbolKind.FUNCTION) is not None:
                return "module function"
            if lookup_imported(table, name, SymbolKind.VARIABLE) is not None:
                return "module variable"
            if lookup_imported(table, name, SymbolKind.MODULE,
                               SymbolKind.SUBMODULE) is not None:
                return "module"
            return None
        if kind == BindingKind.VARIABLE:
            return "module variable"
        if kind == BindingKind.FUNCTION:
            return "module function"
        if kind == BindingKind.MODULE:
            return "module"
        return None

    def spelled_type_target(self, binding: 'NameBinding | None', name: str
                            ) -> 'tuple[str | None, str] | None':
        """What a type position whose head `name` resolved to `binding`
        may take by spelling, as `(module, name)` -- a builtin scalar or a
        type alias: `name` itself when it binds nothing here or binds the
        builtin (`(None, name)`), the import's defining module and name when
        it imports a type (`lookup_imported`); None for anything else, which
        names no type."""
        if binding is None or self.builtin_target(binding) == name:
            return None, name
        if binding.kind == BindingKind.IMPORTED_NAME:
            return lookup_imported(self.module_attributes, name,
                                   *self._TYPE_SYMBOLS)
        return None

    def receiver_self_in_scope(self) -> bool:
        """True when 'self' in the current function scope is the method
        receiver (a closure captures it as the C++ this pointer -- an
        alias), not an ordinary local/param that happens to be named self."""
        f = self.func.current_function
        return (isinstance(f, TpyFunction) and f.is_method
                and not f.is_staticmethod)

    def is_module_init(self, func: object) -> bool:
        """Whether `func` is the module's `__tpy_init` carrier."""
        return func is not None and func is self.module_init_function

    @property
    def is_top_level(self) -> bool:
        """Whether the body being analyzed is the module's own statements
        (its `__tpy_init` carrier) -- not a function, a nested def or
        generator expression inside them, nor a class constant."""
        return self.is_module_init(self.func.current_function)

    def enclosing_function(self) -> 'TpyFunction | None':
        """The function whose body the nested def being analyzed sits in."""
        scope = self.func.current_scope
        while scope is not None and not scope.function_root:
            scope = scope.parent
        outer = scope.outer_function if scope is not None else None
        return outer if isinstance(outer, TpyFunction) else None

    def body_open_type_params(self) -> frozenset[str]:
        """The type parameters open in the body under analysis that an
        instantiation may bind to `Own[X]`: its root function's (a nested
        def, a lambda, a genexpr see their enclosing body's), and, in a
        method, its class's where the class is one TPy emits. A method
        re-declaring its class's parameter names the class's."""
        root = self.func.body_root
        if not isinstance(root, TpyFunction):
            root = self.func.current_function
        rec = self.record_ctx.record
        info = self.registry.get_record(rec.name) if rec is not None else None
        return body_open_type_params(
            (root.type_params or ()) if isinstance(root, TpyFunction) else (),
            info.qualified_name() if info is not None else None)

    def in_generic_scope(self) -> bool:
        """Whether the body under analysis may name a type parameter as a
        type argument."""
        ns = self.func.current_ns
        return ns is not None and next(ns.type_param_levels(), None) is not None

    def in_function_body(self) -> bool:
        """Whether the code being analyzed is a `def`'s body, not the
        module's own statements nor a class-constant initializer."""
        func = self.func.current_function
        return isinstance(func, TpyFunction) and not self.is_module_init(func)

    def binds_module_slot(self, name: str,
                          body: 'TpyFunction | None' = None) -> bool:
        """Whether `name` bound in `body` (default: the body being analyzed)
        is a module global's namespace-scope storage, not a `__tpy_init`
        local: `body` is the carrier and its binding has `module_slot`."""
        if body is None or body is self.func.current_function:
            return self.is_top_level and self._slot_binding(name)
        return self.is_module_init(body) and self.is_module_slot_name(name)

    def is_module_slot_name(self, name: str) -> bool:
        """Whether the module's own statements bind `name` in a module slot.
        One Python scope: when they do, every binding of the name there
        (a block's included) is that slot's."""
        binding = (self.global_ns.lookup_local(name)
                   if self.global_ns is not None else None)
        return binding is not None and binding.module_slot

    def fact_kills(self, stmts: 'list[TpyStmt]',
                   extra_exprs: 'list[TpyExpr] | tuple[TpyExpr, ...]' = (),
                   ) -> 'FactKills':
        """`prescan.collect_fact_kills` over the shared statement
        summaries."""
        return collect_fact_kills(stmts, extra_exprs=extra_exprs,
                                  table=self.write_summaries)

    def manager_exit_runs_code(self, manager_type: 'TpyType') -> bool | None:
        """Whether leaving a `with` over a manager of `manager_type` runs
        TPy code: a record that is not native (None: not a record)."""
        rec = self.registry.get_record_for_type(
            unwrap_readonly(unwrap_own(unwrap_ref_type(manager_type))))
        return None if rec is None else not rec.is_native

    def _slot_binding(self, name: str) -> bool:
        """Whether the binding `name` resolves to here is itself the module
        slot's (`NameBinding.module_slot`)."""
        ns = self.func.current_ns or self.global_ns
        binding = ns.lookup(name) if ns is not None else None
        return isinstance(binding, NameBinding) and binding.module_slot

    def reads_module_slot(self, name: str) -> bool:
        """Whether `name` read here resolves to a module global's
        namespace-scope storage (`NameBinding.module_slot`), not to a local
        of the body being analyzed."""
        if self._slot_binding(name):
            return True
        ns = self.func.current_ns or self.global_ns
        binding = ns.lookup(name) if ns is not None else None
        if not isinstance(binding, NameBinding):
            return False
        # The module's own statements are one Python scope: a block's
        # binding of a name they bind in a module slot is that slot's
        # (`is_module_slot_name`) -- a comprehension's target is not.
        return (self.is_top_level and not self.in_comprehension
                and binding.kind == BindingKind.VARIABLE
                and self.is_module_slot_name(name))

    def is_module_slot_stmt(self, stmt: 'TpyStmt') -> bool:
        """True when `stmt` is the module-level statement whose bindings get
        namespace-scope storage: a direct element of the module's statement
        list, not one nested in a block body and not a synthetic init temp."""
        return self.is_top_level and stmt is self.current_module_stmt

    def preregister_global(self, stmt: 'TpyVarDecl',
                           actual_type: 'TpyType', *,
                           constant: ConstantDecl | None = None) -> None:
        """Bind the module's own declaration `stmt` as a global of type
        `actual_type` before the statements that read it are analyzed: an
        annotated slot to every `global` writer and importer; a module
        `Final` declares `constant`."""
        actual_type = self.define_module_global(
            stmt.name, actual_type, stmt.loc.line if stmt.loc else 0)
        self.annotated_globals.add(stmt.name)
        self.global_ns.bind_variable(stmt.name, actual_type,
                                     constant=constant)
        install_binding(
            self.module_attributes, stmt.name,
            SymbolKind.VARIABLE, actual_type,
        )

    def define_module_global(self, name: str, var_type: 'TpyType | None',
                             line: int) -> 'TpyType | None':
        """Record a module-slot binding and return the type recorded. The
        single writer of the module's global tables, so the export
        collection, the storage-durability checks and the order-aware
        codegen all see one verdict. A tuple global borrows what its write
        parks, so no element is owned by the binding: the per-element `Own`
        is stripped here, once, for every reader.

        `top_level_decls` keeps the EARLIEST line, so a use between two
        re-declarations still resolves against the global."""
        if var_type is not None:
            var_type = global_tuple_binding_type(var_type)
        self.global_scope.define(name, var_type)
        if self.global_ns is not None:
            binding = self.global_ns.lookup_local(name)
            if binding is None or binding.kind != BindingKind.VARIABLE:
                self.global_ns.bind_variable(name, var_type)
                binding = self.global_ns.lookup_local(name)
            binding.module_slot = True
        prior = self.top_level_decls.get(name)
        self.top_level_decls[name] = line if prior is None else min(prior, line)
        return var_type

    def self_names_receiver(self) -> bool:
        """True when a read of the name `self` here resolves to a method
        receiver (`self_site_is_receiver` of the binding it resolves to)."""
        return self.self_site_is_receiver(self.binding_site("self"))

    def self_site_is_receiver(self, site: object) -> bool:
        """True when `self` bound at `site` (a climb node's, or a read's
        `binding_site`) is a method receiver -- this method's, or an
        enclosing method's read from a nested def -- rather than an ordinary
        binding that happens to be named `self` (a comprehension target, a
        lambda's or a free function's param, a generator expression's
        capture, a nested def's own param, which shadows the enclosing
        method's receiver). The site, not the scope asking, decides: a
        climb reaches the receiver from inside a scope whose own `self` is
        another binding."""
        if site is not None:
            return False
        own = self.func.current_param_name_to_idx.get("self")
        if own is not None and own >= 0:
            return False
        return self.receiver_self_in_scope() or self.func.outer_self_is_receiver

    def self_receiver_index(self) -> int | None:
        """The index mutation facts file a write through `self` under: -1
        for a receiver (the self_mutated flag), the param's own index where
        `self` is an ordinary param, None where it is neither."""
        if self.self_names_receiver():
            return -1
        return self.func.current_param_name_to_idx.get("self")

    def receiver_credits(self, recv: TpyExpr) -> list[ReceiverCredit]:
        """Every name a mutating call on `recv` writes (the POINTEE climb
        under MAY: through a call, each operand its result may point into),
        each with what its mutation is deferred to Phase 2 under
        (`MutationCallEdge.receiver_idx` and `bindings`, the mark taken only
        when the callee turns out to mutate its self), or nothing when the
        name is marked at once. One answer for the call-edge recorder and
        the receiver credit, so a deferred receiver always has its edge.

        What a name reaches is `write_reach`'s answer -- the parameters
        and the receiver past its member paths, borrows and loop bindings
        (element-stepped through a loop binding), and in a nested def the
        enclosing function's names. A handle receiver runs the call on its
        referent, never on the storage the handle was read out of, so it is
        marked at once; so is a receiver reaching only a nested def's own
        parameters, whose edges the enclosing function never sees."""
        fn = self.func
        if is_bound_callee(recv):
            # A filled default's static call names its class, no storage.
            return []
        roots = storage_roots(recv, Use.POINTEE, self.get_expr_type,
                              MayLend(self))
        handle = is_indirection_type(self.get_expr_type(recv))
        out: list[ReceiverCredit] = []
        for name in roots.writes().names:
            reach = WriteReach() if handle else self.write_reach(name)
            if fn.in_nested_def and reach.params:
                out.append(ReceiverCredit(name))
                continue
            out.append(ReceiverCredit(name, reach.params, reach.bindings,
                                      reach.captured))
        return out

    def mark_param_mutated(self, key: StorageKey | SitedKey, *,
                           through_field: bool = False,
                           via_element: bool = False,
                           protocol_only: bool = False,
                           via: str | None = None) -> None:
        """Mark a function parameter as directly mutated (Phase 1 of mutation inference).

        `key` is the storage written: a name, or a member path a loan was
        filed under. For 'self': sets current_self_mutated (method
        self-mutation tracking). For regular params: adds to
        current_mutated_param_names. Every storage the write reaches is
        found by `storage_climb`: through loop bindings to what they iterate,
        and through element/field/ptr borrows to their source storage (when
        v = items[i] and v.field is written, the write reaches items).

        ``through_field``: the mark is of a kind that crosses member paths
        at all -- a write (field/subscript/slice assignment, del), a mutating
        call or method -- so a field-path borrow root (`o.items` -> `o`)
        climbs to the owning param when the loan says a write through it
        writes the root (`LoanInfo.holds_root`). A rebind mark does not:
        re-pointing an alias writes nothing.

        ``via_element``: the mark reached this name by climbing from something
        it LENDS (a loop variable over it, a borrow off it), so the mutation
        is of the storage the name hands out, not of the name itself. That
        is the fact a caller who passed the name through a lending call (a
        combinator) needs: the callee's own advance of the combinator is not
        a write into the caller's containers.

        ``protocol_only``: the write is through the name's structural
        protocol; it stays one only at a node reached as the name itself --
        storage reached through an element or a borrow is written directly.

        ``via``: the callable value whose call writes (`NestedMutationMark.via`).
        """
        fn = self.func
        start = (key if isinstance(key, StorageKey) else key.key).as_name()
        alias_of = (self.protocol_alias_param(start)
                    if protocol_only and start is not None and not via_element
                    else None)
        for node in self.storage_climb(key, through_field=through_field,
                                       via_element=via_element):
            name = node.key.as_name()
            receiver = (name == "self"
                        and self.self_site_is_receiver(node.site))
            through_protocol = protocol_only and (
                (not node.via_element and not node.handle)
                or (alias_of is not None and name == alias_of))
            self.note_closure_mark(NestedMutationMark(
                node.key, through_field=node.through_field,
                structural=False, via_element=node.via_element,
                receiver=receiver, protocol_only=through_protocol,
                via=via), node.site)
            if receiver:
                fn.current_self_mutated = True
                if node.via_element:
                    fn.current_elem_mutated_param_names.add("self")
            elif self.is_param_node(node):
                fn.current_mutated_param_names.add(name)
                if not through_protocol:
                    fn.current_nonprotocol_mutated_param_names.add(name)
                if node.via_element:
                    fn.current_elem_mutated_param_names.add(name)

    def protocol_alias_param(self, name: str) -> str | None:
        """The parameter `name` is, or aliases whole, read at the same
        structural protocol it declares: the climb from `name` reaches one
        parameter (however many times) and crosses no member path, loop binding or handle on
        the way. A write through the protocol of such a name is one through
        the parameter's protocol."""
        proto = structural_protocol_slot(self.declared_type(name))
        if proto is None:
            return None
        nodes = self.storage_climb(StorageKey.of_name(name), members=True)
        if any(n.key.members or n.loop_elem or n.handle for n in nodes):
            return None
        # A re-seat to the same parameter (on a branch, in a loop) reaches
        # it once more: the parameter, not the node, must be unique.
        params = {n.key.as_name() for n in nodes if self.is_param_node(n)}
        if len(params) != 1:
            return None
        param, = params
        if protocol_slot(self.declared_type(param)) != proto:
            return None
        return param

    def mark_param_structurally_mutated(self, key: StorageKey | SitedKey
                                        ) -> None:
        """Mark a parameter as structurally mutated (append/insert/clear/del/etc.).

        Structural mutations invalidate element references -- this is separate from
        mark_param_mutated which also fires for element-ref taking (a = items[0]).
        Traces loop variables back to their source iterables transitively:
        restructuring an element is a write THROUGH the source; the element
        fact is recorded by the plain mark every caller pairs this one with,
        whose climb takes the same step. A member path names no parameter
        and iterates nothing.
        """
        fn = self.func
        for node in self.storage_climb(key, borrows=False, members=False,
                                       fallback=False):
            name = node.key.as_name()
            receiver = (name == "self"
                        and self.self_site_is_receiver(node.site))
            self.note_closure_mark(NestedMutationMark(
                node.key, through_field=False, structural=True,
                via_element=False, receiver=receiver), node.site)
            if receiver:
                fn.current_self_struct_mutated = True
            elif self.is_param_node(node):
                fn.current_struct_mutated_param_names.add(name)

    def mark_param_returned(self, key: StorageKey | SitedKey, *,
                            storage: bool = False) -> None:
        """Mark a parameter as contributing to the return value (8b).

        Called when returning a reference derived from param storage, so we
        can record return_borrows_from on FunctionInfo. Mirrors mark_param_mutated
        but writes to current_returned_param_names instead -- or, with
        `storage`, to current_storage_returned_param_names, for a root found
        by the place climb (`Use.PLACE`).

        A member path (`self.inner`, from `return self.inner.get()` or from
        an alias of `b.m`) lends its owning param: unlike the mutation mark
        there is nothing speculative to guard -- unless the field only
        POINTS at the storage. A returned local alias (`t = b.m; return t`)
        lends what it borrows from, and every source of a re-seated one:
        the caller cannot tell which is live.
        """
        marked = (self.func.current_storage_returned_param_names if storage
                  else self.func.current_returned_param_names)
        for node in self.storage_climb(key, proven_only=True, members=True,
                                       self_is_root=True, fallback=False,
                                       writes=False):
            name = node.key.as_name()
            if name == "self":
                marked.add("self")
            elif self.is_param_node(node):
                marked.add(name)

    def escape_marks(self, value: TpyExpr, slot: TpyType, *,
                     position: 'EscapePosition') -> None:
        """What a borrow of `value` escaping through the return / yield
        `slot` does to the roots it lends: the caller may write each root
        the slot grants write access to (`slot_lent_roots`, readonly slots
        and elements none), and every root is recorded as lent
        (`mark_param_returned`; the place climb's roots as the storage).

        One routine for both positions; where they differ is stated here.
        A yield records nothing for a readonly or borrowing-view slot (a
        return records the provenance) and marks no loop variable a borrow
        tuple lends writable.

        The climbs follow a returned call into what its result may point
        into (MAY: `return inner(items)` where `inner` borrows its param
        -> items); a source that grants no write (a readonly callee, a
        `Ptr` operand) is not marked written. The provenance recorded is
        proven only: a guess about a pending callee would be read back as
        this function's own fact by every later caller."""
        type_of = self.get_expr_type
        may = MayLend(self)
        borrow_tuple = escaping_borrow_tuple(slot)
        view = is_borrowing_view_type(slot)
        # A slot holding an open `T` may lend: whatever its bound, `T` may be
        # instantiated at a view (`Span`, `StrView`). An `Own` slot holds
        # what it was handed.
        if (slot.is_value_type() and not view and borrow_tuple is None
                and (isinstance(unwrap_readonly(slot), OwnType)
                     or not contains_type_kind_param(slot))):
            return
        is_yield = position is EscapePosition.YIELD
        if is_yield and borrow_tuple is None and (
                view or isinstance(slot, ReadonlyType)):
            return
        if borrow_tuple is not None:
            bare, ro = borrow_tuple
            holder = slot_lent_roots(value, bare, Use.HOLDER, type_of, may)
            storage = slot_lent_roots(value, bare, Use.PLACE, type_of, may)
            writes = (slot_lent_roots(value, bare, Use.PLACE, type_of, may,
                                      write_only=True)
                      if escaping_borrow_writes(slot) else Roots())
        else:
            holder = storage_roots(value, Use.HOLDER, None, may)
            storage = storage_roots(value, Use.PLACE, type_of, may)
            writes = storage if escaping_borrow_writes(slot) else Roots()
        # A returned reference grants the caller write access, so the climb
        # must reach a field-path borrow root (`b = o.f; return b` -> o),
        # matching the direct `return o.f` form. A loop variable lent
        # writable through a returned tuple member must not bind const.
        mark_roots(self, writes, MarkRequest(
            through_field=True,
            loop_vars=borrow_tuple is not None and not is_yield))
        for name in holder.proven().names:
            self.mark_param_returned(StorageKey.of_name(name))
        for name in storage.proven().names:
            self.mark_param_returned(StorageKey.of_name(name), storage=True)

    def read_may_repeat(self, read: 'TpyName') -> bool:
        """`read` may run more than once on one binding of its name: a loop
        body or `while` condition the name is live around, a comprehension's
        per-item part, a lambda body (`liveness` `repeated_reads`), or a
        nested def's body reading an enclosing name."""
        return (read in self.repeated_reads
                or read.name in self.func.nested_free_names)

    def consume_name(self, read: 'TpyName', cause: ConsumeCause,
                     node: 'TpyExpr | TpyStmt') -> None:
        """`read` consumes its binding, so a later read of it is an error
        (`check_read_not_consumed`). A traversal that may run again on the
        same binding is an error (`read_may_repeat`); a consuming method
        call or an await inside a loop body, of a name bound outside it, is
        one by the scope-depth loop guard."""
        name = read.name
        if cause is ConsumeCause.TRAVERSAL:
            if self.read_may_repeat(read):
                in_loop = self.func.loop_depth > 0
                where = ("inside a loop" if in_loop
                         else "where it may run more than once")
                raise self.error(
                    f"Cannot traverse '{name}' {where}: "
                    f"{self._owning_iterable_note(read)}", node)
            self.func.consume_log.append(name)
        elif (cause is not ConsumeCause.CORO_BIND
              and self.func.loop_depth > 0
              and self.func.var_scope_depth.get(name, 0)
              < self.func.current_scope.depth):
            if cause is ConsumeCause.AWAIT:
                raise self.error(
                    f"Cannot await coroutine '{name}' inside a "
                    f"loop; the handle is single-use and is not re-bound "
                    f"each iteration", node)
            raise self.error(
                f"Cannot consume '{name}' inside a loop; "
                f"the variable is not re-bound each iteration", node)
        self.func.consumed_vars.add(name)
        self.func.consume_causes[name] = (cause, read)

    def _owning_iterable_note(self, read: 'TpyName') -> str:
        t = self.get_expr_type(read)
        shown = unwrap_ref_type(t) if t is not None else "Iterable[Own[T]]"
        return (f"an owning iterable ({shown}) is traversed once; copy it "
                f"first: `xs = list({read.name})`")

    def consume_traversal(self, expr: 'TpyExpr',
                          node: 'TpyExpr | TpyStmt') -> None:
        """`expr` lands in a slot that traverses it or binds it to another
        name: a name of an owning iterable is consumed there
        (`traversed_once`), once, at the committed analysis."""
        read = peel_coerce(expr)
        if not isinstance(read, TpyName):
            return
        if self.trial_depth or not self.slot_step_commits():
            return
        if read in self.comp_var_reads:
            return
        t = self.get_expr_type(read)
        if t is None or not traversed_once(t, self.registry):
            return
        self.consume_name(read, ConsumeCause.TRAVERSAL, node)

    def check_read_not_consumed(self, expr: 'TpyName') -> None:
        """A read of a consumed name is an error, naming what consumed it."""
        name = expr.name
        if name not in self.func.consumed_vars:
            return
        cause, by = self.func.consume_causes[name]
        # A re-analysis of the consuming read itself.
        if by is expr:
            return
        if cause is ConsumeCause.TRAVERSAL:
            raise self.error(
                f"Cannot use '{name}' after it was consumed: "
                f"{self._owning_iterable_note(by)}", expr)
        raise self.error(
            f"Cannot use '{name}' after it was consumed by a consuming method call",
            expr,
        )

    def consumed_since(self, mark: int, end: 'int | None' = None
                       ) -> frozenset[str]:
        """The names traversed anywhere between `consume_log` holding
        `mark` and `end` (now) entries: what a point control may reach from
        anywhere in that region finds consumed."""
        return frozenset(self.func.consume_log[mark:end])

    def traversed_now(self) -> frozenset[str]:
        """The consumed names a traversal consumed."""
        return frozenset(
            n for n in self.func.consumed_vars
            if self.func.consume_causes.get(n, (None,))[0]
            is ConsumeCause.TRAVERSAL)

    def mark_own_param_consumed(self, name: str) -> 'OwnSlot | None':
        """Mark an Own[T] param as consumed (stored, forwarded, or
        returned); the slot marked, if any."""
        self.assert_slot_effect("an Own parameter's consumption")
        if name in self.func.current_param_names:
            slot = OwnSlot(name)
        elif name in self.func.own_consume_aliases:
            slot = self.func.own_consume_aliases[name]
        else:
            return None
        self.func.current_consumed_own_params.add(slot)
        return slot

    def mark_own_element_consumed(self, name: str, index: int) -> None:
        """Mark owned element `index` of tuple param `name` consumed -- moved
        out on its own while the tuple's other elements stay."""
        self.assert_slot_effect("an Own element's consumption")
        if name in self.func.current_param_names:
            self.func.current_consumed_own_params.add(OwnSlot(name, index))

    @contextmanager
    def consuming(self, operand: 'TpyExpr', *, readonly: 'bool | None' = None,
                  loop: bool = False,
                  awaits: bool = False) -> 'Iterator[HandleConsumer]':
        """Analyze `operand` under its consumer (`HandleConsumer`). One left
        unsettled at the end credits as a non-readonly consumer -- unless
        the consumer resolves only after (`awaits`: `settle_operand`)."""
        entry = (self.awaiting_consumers.get(operand) if awaits else None)
        if entry is None:
            entry = HandleConsumer(operand, readonly, loop)
            if awaits:
                self.awaiting_consumers[operand] = entry
        self.handle_consumers.append(entry)
        try:
            yield entry
        finally:
            self.handle_consumers.remove(entry)
            if entry.readonly is None and not awaits:
                entry.settle(False)

    def settle_operand(self, operand: 'TpyExpr', readonly: bool) -> None:
        """The consumer of an operand analyzed before it resolved: the
        credits its handle-lending call filed apply unless `readonly`."""
        if not self.awaiting_consumers:
            return
        entry = self.awaiting_consumers.pop(peel_coerce(operand), None)
        if entry is not None:
            entry.settle(readonly)

    def handle_consumer(self, operand: 'TpyExpr') -> 'HandleConsumer | None':
        """The consumer `operand` is being analyzed for, if it is the
        innermost one's operand."""
        heads = self.handle_consumers
        return heads[-1] if heads and heads[-1].operand is operand else None

    def recorded_handover(self, arg: TpyExpr) -> 'OwningArg | None':
        """The hand-over verdict settlement recorded on owning element
        argument `arg`'s record (`SourceRecord.handover`); None before the
        record is published -- once the module's bodies are analyzed, every
        such argument has one."""
        rec = self.source_records.get(peel_value_wrappers(arg))
        handed = rec.handover if rec is not None else None
        assert handed is not None or (
            self.completed_phase < PHASE_ANALYZE_BODIES), (
            "an argument at an owning element slot has no hand-over record",
            arg)
        return handed

    def keeps(self, read: 'TpyExpr | None') -> 'frozenset':
        """The leaves name read `read` may not give away, as sema recorded
        them at the read (`read_keeps`): empty for a read that keeps none
        and for any other expression."""
        return self.read_keeps.get(read, frozenset()) if read is not None \
            else frozenset()

    def is_last_use(self, expr: 'TpyExpr | None') -> bool:
        """Sema's last-use verdict for one name read, as sema left it: the
        liveness mark minus every retraction sema made -- at the use (a
        hidden borrow demoting the move (`demoted_by_hidden_borrow`), a live
        closure capturing the source) or later in the body (a `finally`
        that still reads a deferred return). The read lowering takes;
        lowering never asks the move verdict itself, which reads the borrow
        state of the moment and retracts marks."""
        return expr in self.all_last_uses

    # ------------------------------------------------------------------
    # View-type family generic accessors
    # ------------------------------------------------------------------

    def view_var_map(self, family: ViewTypeFamily) -> dict[str, int]:
        """Variable-name -> var_id mapping for the given family."""
        if family.pending_type_class is PendingStrType:
            return self.func.variable_to_str_var
        return self.func.variable_to_bytes_var

    def view_source_borrows_map(self, family: ViewTypeFamily) -> dict[StorageKey, set[int]]:
        """Source-storage -> set of borrowing var_ids for the given family."""
        if family.pending_type_class is PendingStrType:
            return self.func.str_source_borrows
        return self.func.bytes_source_borrows

    def view_pending_resolutions(self, family: ViewTypeFamily) -> list[int]:
        """Pending resolution list for the given family."""
        if family.pending_type_class is PendingStrType:
            return self.func.pending_str_resolutions
        return self.func.pending_bytes_resolutions

    def view_vars(self, family: ViewTypeFamily) -> dict[int, ViewVarInfo]:
        """Var-id -> ViewVarInfo registry for the given family."""
        if family.pending_type_class is PendingStrType:
            return self.str_vars
        return self.bytes_vars

    def declare_local(self, name: str, scope_depth: int, *,
                      block_depth: int | None = None) -> None:
        """`name` is declared here: at scope depth `scope_depth`
        (`var_scope_depth`) and in the block of the innermost open compound
        statement, or of `block_depth` (`decl_block_depth`). The declaration-site writer of both tables (a hoist moves a
        depth through `record_branch_decls`, a loop scope restores one
        through `restore_local_decl`), so no declaration site can leave the
        block rule reading a missing entry."""
        self.func.var_scope_depth[name] = scope_depth
        self.func.decl_block_depth[name] = (
            len(self.func.compound_stack) if block_depth is None
            else block_depth)

    def local_decl_of(self, name: str) -> tuple[int | None, int | None]:
        """`name`'s `declare_local` entry, for `restore_local_decl`."""
        return (self.func.var_scope_depth.get(name),
                self.func.decl_block_depth.get(name))

    def restore_local_decl(self, name: str,
                           saved: tuple[int | None, int | None]) -> None:
        """Put back what `local_decl_of` saved, at the end of a binding
        narrower than the body (a loop or comprehension variable)."""
        for table, value in ((self.func.var_scope_depth, saved[0]),
                             (self.func.decl_block_depth, saved[1])):
            if value is None:
                table.pop(name, None)
            else:
                table[name] = value

    def is_reseated(self, name: str) -> bool:
        """Whether `name`'s storage can be replaced or destroyed at some point
        of this body whose order against a use is not tracked: a rebind, a
        nested def's `nonlocal` rebind, or a `del`."""
        return (name in self.func.current_reassigned_vars
                or name in self.func.nested_nonlocal_rebinds
                or name in self.func.deleted_names)

    def view_needs_owned(self, info: ViewVarInfo) -> bool:
        """Whether the facts recorded so far force this view local to OWN.

        The one predicate behind every storage answer for a str/bytes local;
        `_resolve_pending_view_types` and `view_storage_verdict` both read it,
        so a use site and the resolution can never disagree on what the facts
        say.

        A module slot owns: bodies analyzed later read it, and may rebind
        or mutate what it was bound from, after the module's statements
        have run.

        A generator/async body hoists every local into the resumable frame,
        which outlives the case-block temps and suspensions the sync
        view-safety judgment assumes the binding shares scope with -- so a
        non-static source forces owned storage there. Locals side of the param
        doctrine in `is_owned_in_coro_frame`; explicit StrView/BytesView
        annotations never enter Pending resolution, so the user's view
        contract is untouched.
        """
        func = self.func.current_function
        in_resumable = (isinstance(func, TpyFunction)
                        and (func.is_generator or func.is_async))
        return bool(
            info.initialized_from_owned
            or info.used_in_augassign
            or info.passed_to_promote_param
            or info.reassigned_from_owned
            or info.source_mutated
            or (in_resumable and info.frame_unsafe_source)
            or (info.module_body
                and self.is_module_slot_name(info.variable_name))
        )

    def view_storage_verdict(self, typ: 'TpyType | None') -> 'TpyType | None':
        """The storage the deduction has decided for an undecided str/bytes
        local -- the ONE answer every consumer of that storage asks for.

        `typ` is the local's binding type; anything that is not a pending view
        gets None, so a caller can spell `verdict(t) or t` and keep its own
        answer for a type that already states its storage. Once
        `_resolve_pending_view_types` has run the settled type is returned
        (`view_storage_settled` says so); before that it is the verdict the
        facts recorded so far imply, walking the alias chain because a source
        that owns forces its aliases to own. A later fact can only promote a
        view to owned, never the reverse, so a consumer that must act during
        body analysis reads a verdict that only gets stricter, and one that
        can wait defers until the answer is settled.
        """
        if not isinstance(typ, PendingViewType):
            return None
        family = typ.family
        registry = self.view_vars(family)
        root = registry.get(typ.var_id)
        if root is None:
            return None
        if root.resolved_type is not None:
            return root.resolved_type
        seen: set[int] = set()
        stack = [typ.var_id]
        while stack:
            var_id = stack.pop()
            if var_id in seen:
                continue
            seen.add(var_id)
            info = registry.get(var_id)
            if info is None:
                continue
            if (info.resolved_type == family.owned_type
                    or (info.resolved_type is None
                        and self.view_needs_owned(info))):
                return family.owned_type
            for src_id in info.source_var_ids:
                src = registry.get(src_id)
                if src is not None and not src.lends_to_aliases:
                    return family.owned_type
            stack.extend(info.source_var_ids)
        return family.view_type

    def view_storage_settled(self, typ: 'TpyType | None') -> bool:
        """Whether `view_storage_verdict` for this local is final -- i.e. the
        resolution pass has run and no further binding can change it."""
        if not isinstance(typ, PendingViewType):
            return False
        info = self.view_vars(typ.family).get(typ.var_id)
        return info is not None and info.resolved_type is not None

    def next_view_var_id(self, family: ViewTypeFamily) -> int:
        """Allocate and return the next var_id for the given family."""
        if family.pending_type_class is PendingStrType:
            vid = self.str_var_counter
            self.str_var_counter += 1
            return vid
        vid = self.bytes_var_counter
        self.bytes_var_counter += 1
        return vid

    # ------------------------------------------------------------------
    # View-type mutation tracking
    # ------------------------------------------------------------------

    def mark_view_source_written(self, typ: TpyType) -> None:
        """A loop variable (or loop-head unpack target) whose source the
        loop may write while it is live: it owns its element, as a view of
        a reseated source does."""
        inner = unwrap_own(unwrap_ref_type(unwrap_readonly(typ)))
        if isinstance(inner, PendingViewType):
            info = self.view_vars(inner.family).get(inner.var_id)
            if info is not None:
                info.source_mutated = True

    def mark_view_borrowers_mutated(self, storage: StorageKey,
                                    family: ViewTypeFamily) -> None:
        """Mark pending view-type borrowers of storage as source-mutated.

        Called at mutation sites so that view resolution falls back to
        the owned type when the view's source storage is mutated.
        Also invalidates field-path borrows: mutating ``p`` invalidates
        views borrowed from ``p.name``, ``p.field``, etc.
        """
        source_borrows = self.view_source_borrows_map(family)
        vars_registry = self.view_vars(family)
        keys = [storage]
        keys.extend(k for k in source_borrows
                    if k != storage and k.has_prefix(storage))
        for key in keys:
            var_ids = source_borrows.get(key)
            if not var_ids:
                continue
            for var_id in var_ids:
                info = vars_registry.get(var_id)
                if info is not None:
                    info.source_mutated = True

    def mark_all_view_borrowers_mutated(self, storage: StorageKey) -> None:
        """Mark borrowers across all view-type families as source-mutated.

        A key rooted at a borrowing local names the same storage as the key
        rooted at what it borrows from (``m = i`` makes ``m.name`` and
        ``i.name`` one buffer), and a view is registered under whichever
        spelling its own source used, so the write marks both.
        """
        keys = {storage, self.func.borrow_tracker.canonical_key(storage)}
        for key in keys:
            for family in VIEW_TYPE_FAMILIES:
                self.mark_view_borrowers_mutated(key, family)

    # ------------------------------------------------------------------
    # Unified container literal lookup
    # ------------------------------------------------------------------

    def track_container_variable(
        self,
        var_name: str,
        pending_type: 'PendingContainerType',
        decl_line: int | None,
    ) -> None:
        """Register `var_name` as a name for the container literal of
        `pending_type`, and the record's name and declaration line."""
        literal_id = pending_type.literal_id
        self.func.variable_to_literal[var_name] = literal_id
        info = self.container_literals[literal_id]
        info.variable_name = var_name
        info.decl_line = decl_line

