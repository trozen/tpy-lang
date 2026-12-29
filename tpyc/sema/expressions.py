"""
TurboPython Expression Analysis

Core expression analysis including literals, names, operators, field access, and subscripts.
"""

from __future__ import annotations
import os
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, fields as dc_fields, replace as dc_replace
from typing import Callable, Iterable, Iterator, Literal, NamedTuple, Sequence, TYPE_CHECKING

from .settled import (Kind, record_after_expr, record_elements,
                      record_operator, record_test, record_value,
                      settle_record)
from ..holders import IterHolder
from ..identity_map import IdentityMap, IdentitySet
from ..parse.imports import outer_name_miss
from ..typesys import protocol_getitem_key, readonly_object, canonical_readonly, inner_type_param_names, make_iterable, make_readonly, ElementEffect
from ..typesys import none_identity_of, pointer_repr_optional, readonly_access, repr_shape, pointer_param_form
from ..typesys import (own_tuple_target, pending_view_of, strip_own_type_args,
                       view_family_for_type, ViewTypeFamily, bare_protocol_param)
from ..typesys import binds_runtime_symbol, body_function_info, callable_part
from ..typesys import is_number_literal
from ..typesys import param_takes_ownership, call_spelling, CallSpellingKind
from ..typesys import contains_reference_type, loan_class, Loan, classify_result_representation, ResultPosition, ResultRepresentation, bound_as_spelled, is_void_like_type
from ..typesys import answers_as_call, element_access_getitem, store_slot_type, store_takes_elements
from ..typesys import protocol_param_infos, requirement_whole_readonly
from ..typesys import CallableResultForm, bare_open_carries, param_holds_callee_copy, result_lends
from ..typesys import (ParamPassing, frame_module_qual,
    same_class,
    TpyType, IntLiteralType, FloatLiteralType, PendingNumType, RecordInfo,
    NominalType, PtrType, OwnType, SendType, SyncType, make_array, make_dict, make_set, make_list, span_as_mutable, PendingListType, ListRepeatType, GenExprType, TupleType, unify_literal_types,
    TypeParamRef, TypeParamKind, ListLiteralInfo, NoneType, AnyType, OptionalType, UnionType, VoidType,
    ReadonlyType, unwrap_readonly, without_readonly, unwrap_qualifiers, PendingContainerType, is_any_str_type, PendingStrType, PendingViewType,
    ValueForm,
    is_any_bytes_type, PendingBytesType,
    make_union,
    ResolvedBinop, FunctionInfo, ParamInfo, UnknownElementType, UNKNOWN_ELEMENT,
    PendingDictType, PendingSetType, DictLiteralInfo, SetLiteralInfo,
    resolve_int_literals, CallableType, make_fn_type, is_fn_type,
    INT32, FLOAT, STR, STRVIEW, CHAR, BOOL, BIGINT, NONE, BASIC_SLICE, SLICE, BYTES, BYTESVIEW, UINT8,
    is_protocol_type, contains_type_param,
    PendingGenericInstanceType, unwrap_ref_type, unwrap_send_sync, make_ref, RefType, is_readonly_result_type,
    is_integer_type, is_any_int_type, is_union_or_optional_type,
    is_callable_type, is_float_type, is_any_float_type, is_numeric_type,
    unwrap_own, coro_struct_owner, collapse_tuple_own_elements, global_binds_by_reference, owned_element_type,
    ConcreteCoroType, make_concrete_gen, is_dyn_protocol,
    RecursiveAliasInstanceType, recursive_union_alternatives)
from ..parse.nodes import (
    TpyTruthRaise, TpyTruthResult, TpyUnionTruth,
    GENEXPR_FUNC_PREFIX, NoneUse, NoneUseKind, SelectUse, TpyVarDecl,
    comp_scope, fresh_copy,
    op_spelling, visible_type_params,
    name_path, walk_expr_tree, walrus_binding_read, walrus_binding_statement,
)
from ..parse import (
    const_tuple_index,
    LambdaParamSite,
    ResultForm,
    TpyExpr, TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyBytesLiteral,
    TpyFStringValue, TpyFString, FSTRING_CONV_NONE, FSTRING_CONV_REPR, FSTRING_CONV_STR,
    FormatSpecFields,
    TpyBoolLiteral,
    TpyNoneLiteral, TpyName, TpyBinOp, TpyChainedCompare, TpyUnaryOp,
    TpyCall, TpyMethodCall, TpyFieldAccess, TpyFunction,
    is_stable_address_lvalue, is_property_getter_read, become_method_call,
    walk_body_stmts,
    TpyArrayLiteral, TpyTupleLiteral, TpyDictLiteral, TpySetLiteral, TpyListRepeat,
    TpyListComprehension, TpyDictComprehension, TpySetComprehension, TpyGeneratorExpression, TpyComprehensionGenerator,
    TpySlice, TpySubscript, SubscriptDunder, TpyCoerce,
    TpyIfExpr, TpyNamedExpr, TpyAwait,
    TpyLambda, TpyStarUnpack,
    TpyStmt, TpyVarDecl, TpyTupleUnpack, TpyAssign, TpyForEach, TpyWith,
    TpyNestedDef, TpyIf, TpyYield, TpyTry, TpyAugAssign,
    collect_name_refs,
    comp_sinks,
)
from .. import qnames
from ..type_def_registry import (
    is_set, is_dict, is_array, is_span, is_varargs, is_list,
    is_fixed_int_type, is_big_int_type, is_bool_type, is_char_type,
    is_basic_slice_type, is_slice_type,
    int_traits_of,
    is_enum_type, is_int_enum_type, enum_info_of, is_value_text_enum_type,
    protocol_getitem, protocol_info_of,
    type_def_of, is_borrowing_view_type,
)
from ..namespace import BindingKind, Blocked, NameBinding
from ..symbol_binding import SymbolBinding, SymbolKind
from .frame_traits import build_closure_frame
from .capture_copies import (capture_type, closure_bindings,
                             sync_write_message, written_capture)
from ..coercions import CoercionContext, resolve_coercion, callable_fit, CallableFit
from ..prescan import (
    expr_to_narrowing_key, bound_names_of, fold_int_constant,
    int_constant_too_wide, storage_spelling,
    walrus_names_of)
from ..diagnostics import Scope, SemanticError, OPTIONAL_NONE_ACCESS_WARNING, not_assigned_message
from .. import qnames
from .context import AnalysisRecord, ConsumeCause, ProbeSlot, GenericCallRoute, CompClauseRoute, CompTarget, CompCandidate, GenericCtorRoute, GenericMethodRoute, StepRoute, GenexprCreation, PENDING_CONTAINER_TYPES, is_body_like_scope, contains_pending_leaf, holds_frame_object, frame_binding_fact, record_frame_binding_roots, call_param_args, CallOperands, binding_source, LambdaResultCheck, LambdaWrites, ClosureWrites, type_param_kind, Operand, PendingLoop, PendingOperation
from .arg_binding import peel_coercions, source_view, written_operands
from ..value_category import (frame_factory_callee, peel_coerce, is_rvalue_source, binds_owned_value, async_result_aliases,
                             return_type_is_cpp_ref, peel_value_wrappers,
                             lent_operands, origin_shared, call_operands,
                             consuming_only, method_owner_type, origin_open)
from .alias_rebind import stamp_bind_kind, unpack_target_records
from .number_compare import (are_numbers, comparison_type, is_number_type,
                             own_number_type)
from .operations import RECORDED_OPS
from .binding_ownership import CompMove, step_handover_paths
from .elem_paths import leaf_paths
from .compatibility import (TupleSink, callable_slot_spelling,
                            fresh_at_borrow_slot)
from .landings import (Boundary, boundary_of, builds_member_wrapper,
                       move_holder, param_boundary,
                       subscript_boundary, union_members)
from .takings import take
from .literal_utils import unary_operand_message
from .narrowing import NarrowingTracker
from .flow_facts import Branch, FlowFacts
from .truth import TruthBuilder
from .dead_arms import (decided_truth, folded_truth, is_truth_select,
                        narrows_past_literal, replace_child,
                        replace_direct_child, truthy_operands)
from .numeric_lattice import widen_numeric_types, join_numeric, smallest_common_int
from .list_elem import (Role, container_call, container_calls, iterated_step,
                        without_mutable_twins,
                        protocol_is_elem_blind)
from .pending_num import (ContainerCells, PENDING_NUM_COERCION,
                          PendingNumCell, PendingNums,
                          int_tparam_conversion,
                          pairs_as,
                          receives_pending, value_leaves,
                          is_pending_num, pending_join, strip_int,
                          pending_leaves,
                          leaves_as_numbers,
                          value_family)
from .type_join import (InferredJoin, JoinOutcome, declared_float_slot,
                        expression_spelling, peel_value,
                        find_int_float_mix, flipped,
                        float_left_open, join_inferred_value_types,
                        literal_mix_message,
                        operand_spelling, python_type_name,
                        select_mix_message)
from .list_literals import IterableHelper
from .slot_hint import (ClassMember, SlotHint, callable_return, element,
                        optional_inner, type_arg)
from .local_deduction import (collect_pending_source_types,
                              mark_pending_list_mutated,
                              note_pending_elem_read, pending_elem_read)
from .bound_check import type_param_bound_error
from .operators import DunderStep, OperatorAmbiguity
from .overloads import (CallShape, OverloadAmbiguityError, pins_const_receiver,
                        typed_source)
from .type_ops import (InferenceBindings, frame_yield_may_borrow, settle_inferred,
                       VALUE_TYPE_PROTOCOL)
from .registration import referent_type
from . import own_copy
from .own_copy import warn_value_call_binding
from .scope_tracker import lend_places, register_binder
from .receiver_calls import (call_mutates_receiver,
                             check_implicit_readonly_receiver,
                             check_readonly_deref_hop,
                             credit_implicit_receiver_call, receiver_is_readonly,
                             record_member_instantiation,
                             record_protocol_arg_calls,
                             check_erased_truth_leaves)
from .storage_walk import Leaf, LeafKind, StorageKey, leaves
from ..storage_trace import StepKind
from .call_lends import ContractReturnLend, ReturnLend, unrooted_callable_result
from .nonlocal_binding import enclosing_scope_facts
from .iter_loans import (keep_head_arguments, iteration_yields_copies, _record_iter_receiver_mutation, genexpr_iterated_roots, iterated_storage, record_iteration_pull,
                         register_iteration_loans)
from .loop_frames import comp_live_region, decide_copies_var, worth_const_ref
from .protocols import (REPRESENTABLE_PROTOCOL, STRINGABLE_PROTOCOL,
                        readonly_fill_note, text_leaves)

if TYPE_CHECKING:
    from ..parse.nodes import SourceLocation
    from .context import OpenCallArgs, SemanticContext
    from .type_ops import TypeOperations
    from .operators import OperatorResolver
    from .protocols import ProtocolChecker
    from .compatibility import TypeCompatibility
    from .statements import StatementAnalyzer
    from .calls import CallAnalyzer
    from .methods import MethodAnalyzer
    from .scope_tracker import ScopeTracker
    from .init_tracker import FlowJoin, InitTracker
    from ..type_def_registry import TypeDef

from tpyc import modules as builtin_modules


def _collect_body_name_refs(stmts: list[TpyStmt],
                           into_lambdas: bool = False) -> set[str]:
    """Collect all name references from a list of statements.

    Walks all expressions in statements to find free variable references.
    Does NOT recurse into nested function definitions (separate scope);
    `into_lambdas` opts into the lambda bodies, which are withheld for the
    same reason -- see `collect_name_refs`.
    """
    names: set[str] = set()

    def on_expr(expr: TpyExpr) -> None:
        names.update(collect_name_refs(expr, into_lambdas=into_lambdas))

    walk_body_stmts(stmts, on_expr, lambda s: None)
    return names


def _sync_marked(t: TpyType) -> bool:
    """Whether a callable slot asks its value to be Sync (`Sync[...]`,
    under `Own` or `Send`)."""
    while isinstance(t, (OwnType, SendType)):
        t = t.wrapped
    return isinstance(t, SyncType)


def _has_pending_literal_below(typ: TpyType, first_own: int) -> bool:
    """`typ` is, or nests, a pending container literal created before literal
    id `first_own`."""
    if isinstance(typ, (PendingListType, PendingDictType, PendingSetType)):
        return typ.literal_id < first_own
    return any(_has_pending_literal_below(t, first_own) for t in typ.inner_types())


def _may_keep_reference(typ: TpyType) -> bool:
    """Whether a binding of `typ` may keep a reference to another object: a
    reference type or an open type parameter, a pointer or borrowing view,
    or an Optional / tuple / union holding one at any depth. Unlike the copy
    question (`contains_reference_type`) a view or pointer counts: it points
    into storage just as a reference does."""
    t = unwrap_readonly(unwrap_own(typ))
    if not t.is_value_type() or t.is_pointer() or is_borrowing_view_type(t):
        return True
    return any(_may_keep_reference(i) for i in t.inner_types())


def _names_rebound_by(stmt: TpyStmt) -> set[str]:
    """The names this ONE statement can leave bound to a different value than
    before: the whole-name binders and walruses prescan enumerates, an
    `except ... as` target, and every `nonlocal` a nested def declares (it may
    run whenever the def is called). An augmented assignment is not one: it
    updates the value the name already has, which keeps its narrowing."""
    names = set() if isinstance(stmt, TpyAugAssign) else set(bound_names_of(stmt))
    names |= walrus_names_of(stmt)
    if isinstance(stmt, TpyTry):
        names.update(h.binding for h in stmt.handlers if h.binding is not None)
    if isinstance(stmt, TpyNestedDef):
        names |= stmt.nonlocal_names
    return names


def _rebound_in(stmts: list[TpyStmt]) -> set[str]:
    """Every name some statement of a body can rebind."""
    names: set[str] = set()
    walk_body_stmts(stmts, lambda e: None,
                    lambda stmt: names.update(_names_rebound_by(stmt)))
    return names


def reject_rebound_iterated_capture(ctx: SemanticContext,
                                    gx: TpyGeneratorExpression,
                                    func: TpyFunction,
                                    rebindable: Iterable[str],
                                    why: str) -> None:
    """A capture an inner `for` clause iterates is iterated across pulls by
    reference to the enclosing variable, so rebinding that variable between
    two pulls pulls the storage out from under the live iteration. `why`
    says what can rebind it."""
    iterated = genexpr_iterated_roots(func)
    for name in rebindable:
        if name in func.capture_params and name in iterated:
            raise ctx.error(
                f"'{name}' is iterated by this generator expression, but {why}; "
                f"bind it to a local first", gx)


def _comp_clause_body(
    expr: 'TpyListComprehension | TpySetComprehension | TpyDictComprehension',
    k: int,
) -> list[TpyExpr]:
    """What runs on every iteration of clause `k`: its filters, every inner
    clause's source and filters, and the element(s)."""
    body = list(expr.generators[k].conditions)
    for later in expr.generators[k + 1:]:
        body += [later.iterable, *later.conditions]
    return body + comp_sinks(expr)


def _nested_def_free_names(func: TpyFunction, local_names: Iterable[str],
                           into_lambdas: bool = False) -> set[str]:
    """Names a nested def's body reads from the scope the `def` is written in
    (`into_lambdas`: its lambdas' bodies too).

    A name local to the def (`local_names`, its
    `SemanticContext.local_names_for`) shadows the enclosing name and is
    not such a read. A `nonlocal` target is the caller's to take out: it
    has the authoritative set, and adds it back as a write THROUGH to the
    enclosing binding.
    """
    return (_collect_body_name_refs(func.body, into_lambdas=into_lambdas)
            - set(local_names))


def _union_like_members(ut: TpyType) -> 'tuple[TpyType, ...]':
    """The variant alternatives of a recursive-union wrapper -- the non-generic
    UnionType's members or a generic instance's alternatives."""
    if isinstance(ut, UnionType):
        return ut.members
    return recursive_union_alternatives(ut) or ()


def star_source_element_type(source: TpyType) -> 'TpyType | None':
    """The element type a `*source` unpack yields, or None when `source` is
    not a sequence an unpack can borrow in place (a list, Array, Span or a
    `*args` body). A by-reference container parameter carries a `Ref[...]`
    wrapper that is only its borrow form, so it unwraps; an owning rvalue
    (`Own[list[...]]`) does not, because a `*args` pack cannot lower one yet
    (print, which only reads the sequence, unwraps it before asking)."""
    inner = unwrap_ref_type(source)
    if (is_array(inner) or is_span(inner) or is_varargs(inner)
            or is_list(inner)):
        return inner.get_element_type()
    if isinstance(inner, PendingListType):
        return inner.element_type
    return None


def generic_constructor_factory(ctx: 'SemanticContext',
                                expr: TpyExpr) -> 'TypeDef | None':
    """The generic type factory an argument-less constructor call such as
    `list()`, `dict()` or `set()` names, whose type arguments only its
    context can give; None for any other expression. The factory is the
    one the callee name's binding builds through (`callee_binding`), as
    `analyze_call` dispatches the call -- never a builtin of the same
    spelling."""
    # The empty container's own analysis spells its record as the call's
    # type; met again at a slot, it is still the factory.
    if not (isinstance(expr, TpyCall) and isinstance(expr.func, TpyName)
            and not source_view(expr).operands
            and (expr.type_args_parse_error is None or None in expr.type_args)
            and (expr.call_type is None
                 or isinstance(expr.call_type, PENDING_CONTAINER_TYPES))):
        return None
    binding = ctx.callee_binding(expr, query=True)
    td = ctx.factory_of_binding(binding) if binding is not None else None
    return td if td is not None and td.param_kinds else None


def _find_list_member(ut: TpyType) -> NominalType | None:
    """Find the list[...] member of a recursive-union wrapper, if any."""
    for m in _union_like_members(ut):
        if is_list(m):
            return m
    return None


def _find_dict_member(ut: TpyType) -> NominalType | None:
    """Find the dict[...] member of a recursive-union wrapper, if any."""
    for m in _union_like_members(ut):
        if is_dict(m):
            return m
    return None


# Largest fixed comprehension that still resolves to a stack Array. Above
# this the per-element pack expansion in tpy::array_from_index (and the stack
# footprint) outweigh the heap save, so resolution falls back to list.
_COMP_ARRAY_MAX_SIZE = 1024

# The fields of a container literal's record its analysis decides: a slot
# step that meets the literal again writes them anew (`keep_literal`).
_LITERAL_ANALYSIS_FIELDS = ("size", "is_global", "has_explicit_annotation",
                            "explicit_type", "coerced_element_type")

# The test harness checks that no expression's analysis runs twice outside
# a trial (`ExpressionAnalyzer._first_analysis`).
_ASSERT_ANALYZED_ONCE = bool(os.environ.get("TPY_ASSERT_ANALYZED_ONCE"))


def _identity_shape(t: TpyType) -> TpyType:
    """The type an `is` operand of type `t` holds its object at: through a
    `Ptr` or an Optional."""
    shape = repr_shape(t)
    if isinstance(shape, OptionalType):
        return repr_shape(shape.inner)
    if isinstance(shape, PtrType):
        return repr_shape(shape.pointee)
    return shape


def _identity_object(t: TpyType,
                     type_param: 'Callable[[TypeParamRef], TpyType | str]',
                     ) -> 'TpyType | str':
    """The object type an `is` operand of type `t` denotes -- a record or
    reference container, held directly, through a `Ptr` or in an Optional
    -- or why it has none: "value", "generic", "maybe-value", "union",
    "protocol", "other". A type parameter is answered by `type_param`
    (`ExpressionAnalyzer._type_param_identity`)."""
    shape = _identity_shape(t)
    if isinstance(shape, TypeParamRef):
        return type_param(shape)
    if is_protocol_type(shape):
        return "protocol"
    if isinstance(shape, (UnionType, RecursiveAliasInstanceType)):
        members = [m for m in _union_like_members(shape)
                   if not isinstance(m, NoneType)]
        if members and all(repr_shape(m).is_value_type() for m in members):
            return "value"
        return "union"
    if isinstance(shape, (AnyType, NoneType)):
        return "other"
    if shape.is_value_type():
        return "value"
    if isinstance(shape, (NominalType, *PENDING_CONTAINER_TYPES)):
        return shape
    return "other"


def _walrus_result_type(resolved: TpyType, value_type: TpyType, *,
                        declared: TpyType | None = None) -> TpyType:
    """The type of a walrus that binds a fresh local of type `resolved`:
    its value's type (a literal stays a literal), except a collapsed
    per-element-Own borrow tuple, whose `(t := ...)[i]` element access must
    agree with the pointer-repr local, and a target whose cells decide the
    type it is `declared` at (lowering declares the target at it), which
    the walrus reads as."""
    if declared is not None and is_pending_num(strip_int(declared)):
        return declared
    res_bare = unwrap_readonly(resolved)
    if isinstance(res_bare, TupleType) and res_bare.has_pointer_repr_element():
        return resolved
    return value_type


def _readonly_result(ret: TpyType) -> TpyType:
    """A result read off a readonly receiver (`make_readonly`), under the
    caller's `Ref` -- a `__getitem__` declared to return a reference carries
    its own `Ref`, which would otherwise end up INSIDE the readonly."""
    return make_readonly(unwrap_ref_type(ret))


def _expr_has_error_return_call(expr: TpyExpr) -> bool:
    """True when the (analyzed) expression contains a call resolved to an
    @error_return function. Mirrors the condition codegen's
    _maybe_error_return_unwrap dispatches on (resolved_function_info with an
    error_return_type), so consumers can tell whether emitting the expression
    will produce a function-targeting unwrap."""
    fi = getattr(expr, 'resolved_function_info', None)
    if fi is not None and fi.error_return_type:
        return True
    # dyn_getattr_call is a call outside children() but needs no traversal
    # ONLY because registration bans @error_return on dyn-attr dunders;
    # revisit here if that ban is ever relaxed.
    # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
    for child in (expr.children() if hasattr(expr, "children") else ()):
        if _expr_has_error_return_call(child):
            return True
    return False


def _sibling_calls(leaf: Leaf) -> list[str]:
    """The names called directly by the calls a leaf of a closure's result
    is the result of, or climbed through (`Leaf.path`): the nested defs of
    the body among them are siblings the result reaches."""
    calls = [step.node for step in leaf.path if step.kind is StepKind.CALL]
    if leaf.at_call:
        calls.append(leaf.node)
    return [c.func.name for c in calls
            if isinstance(c, TpyCall) and isinstance(c.func, TpyName)]


def _captured_state(ctx: 'SemanticContext', closure: 'TpyNestedDef | TpyLambda',
                    seen: IdentitySet | None = None) -> str | None:
    """How a diagnostic names the first capture of `closure` that is state
    its signature says nothing about, None when it captures none: a capture
    whose type is state (`_is_state`), or a nested def that captures state
    in turn. `seen` breaks a cycle of nested defs capturing each other, so
    the verdict does not depend on which is asked first."""
    seen = IdentitySet() if seen is None else seen
    if closure in seen:
        return None
    seen.add(closure)
    bindings = closure_bindings(ctx, closure).bindings
    siblings = ctx.func.closure_captured_defs.get(closure) or {}
    for name in closure.captured_names:
        sibling = siblings.get(name)
        if isinstance(sibling, TpyNestedDef):
            inner = _captured_state(ctx, sibling, seen)
            if inner is not None:
                return f"'{name}', which captures {inner}"
            continue
        t = capture_type(closure, name, bindings.get(name))
        if t is None or _is_state(t):
            return f"'{name}'"
    return None


def _is_state(t: TpyType, owned: bool = False) -> bool:
    """Whether a value of type `t` held by a callable is state a borrow
    result could point into: a part that may hold a pointer, view or
    reference (`loan_class`), or that holds a reference type by value
    (`contains_reference_type`) -- unless `owned`, an `Own[T]` result the
    caller takes over. A `Callable` part is judged by its return
    (`_callable_is_state`) rather than by `loan_class`'s UNKNOWN for every
    std::function; the walk mirrors `_storage_loan_class`'s aggregates only
    to reach such parts. A pending literal counts as the type its
    default form spells."""
    if isinstance(t, PendingViewType):
        t = t.family.owned_type
    t = bound_as_spelled(leaves_as_numbers(t), lists=True)
    bare = unwrap_readonly(unwrap_send_sync(t))
    if isinstance(bare, OwnType):
        return _is_state(bare.wrapped, owned)
    if isinstance(bare, CallableType):
        return bare.is_template or _callable_is_state(bare)
    if isinstance(bare, TupleType):
        return any(_is_state(e, owned) for e in bare.element_types)
    if isinstance(bare, (OptionalType, UnionType)):
        return any(_is_state(m, owned) for m in bare.inner_types()
                   if not is_void_like_type(m))
    td = type_def_of(bare) if isinstance(bare, NominalType) else None
    if td is not None and td.owns_elements and bare.type_args:
        return any(_is_state(a, owned) for a in bare.type_args
                   if isinstance(a, TpyType))
    return (loan_class(bare).holds is not Loan.NO
            or (not owned and contains_reference_type(bare, held_only=True)))


def _callable_is_state(c: CallableType) -> bool:
    """Whether a `Callable` value may hand back storage of its own target.
    Rule R roots a bare reference-type or `readonly` result in the
    arguments. Every other result the std::function hands back by value,
    as the caller's own (`Own[T]` or not): it is state only when it may
    hold a pointer, view or reference (`Ptr[P]`, `Span[P]`, an open type
    parameter)."""
    if c.returns_borrow():
        return False
    ret = c.return_type
    if (classify_result_representation(
            ret, position=ResultPosition.ERASED_CALLABLE)
            is ResultRepresentation.ERASED_VOID):
        return False
    return _is_state(ret, owned=True)


def _temp_root_spelling(root: TpyExpr) -> str | None:
    """How a diagnostic names the call that creates a temporary: its callee
    with the arguments elided, or None when the callee has no short name."""
    if isinstance(root, TpyCall) and isinstance(root.func, TpyName):
        return f"{root.func.name}(...)"
    if isinstance(root, TpyMethodCall):
        obj = storage_spelling(root.obj)
        return f"{obj}.{root.method}(...)" if obj is not None else None
    return None


def membership_is_call(contains: FunctionInfo) -> bool:
    """Whether `x in h` is the call `h.__contains__(x)` to the resolved
    (instantiated) `contains`, rather than the membership render of a
    binding with a C++ lookup of its own -- a free function, or a member
    spelled other than the dunder is named -- which compares the needle as
    written. A lookup that takes the needle over (`Own[T]`) is the call
    too: the caller copies a live needle, as for the explicit call; so is
    a member or free function C++ picks among its set again
    (`reresolved_by_cpp`), whose variant only the needle received as the
    call's argument pins."""
    if contains.reresolved_by_cpp:
        return True
    spelling = call_spelling(contains)
    return (not (spelling.kind is CallSpellingKind.FREE
                 or (spelling.kind is CallSpellingKind.MEMBER
                     and spelling.text != contains.name))
            or param_takes_ownership(contains.params[0].type))


class FunctionRefMatch(NamedTuple):
    """The function a name passed at a callback slot resolves to
    (`ExpressionAnalyzer._match_function_to_hint_data`): its type
    arguments when generic, and its fit at the slot."""
    info: FunctionInfo
    type_args: tuple[TpyType, ...] | None
    fit: CallableFit


class SubscriptViews(NamedTuple):
    """A subscript's dunder set of one form on one receiver, substituted
    at the receiver's type args (`ExpressionAnalyzer.subscript_views`)."""
    receiver: TpyType
    kind: SubscriptDunder
    overloads: list[FunctionInfo]
    views: list[FunctionInfo]
    subst: dict[str, TpyType | int]

    @property
    def shape(self) -> CallShape:
        """The shape of the dunder call of this form: the key, and a
        store's value."""
        return CallShape(2 if self.kind is SubscriptDunder.SET else 1)


@dataclass(frozen=True)
class ImplicitDunderPick:
    """What `resolve_implicit_dunder` ranked: the set at the receiver's
    type args, and the winner there and as registered (None: no variant
    takes the call)."""
    candidates: list[FunctionInfo]
    type_subst: dict
    matched: FunctionInfo | None
    original: FunctionInfo | None


class _CompClauseFinish:
    """The bookkeeping of comprehension clause `k` of `expr` that reads what
    its step hands over (`step_handover`), run once its consumption is
    decided (`_settle_comp_consumption`)."""

    def __init__(self, ctx: SemanticContext, expr: TpyExpr, k: int,
                 elem_type: TpyType) -> None:
        self.ctx, self.expr, self.k, self.elem_type = ctx, expr, k, elem_type

    def __call__(self) -> None:
        gen = self.expr.generators[self.k]
        # Whether the targets bind const-ref is decided once every write
        # through them is known (`resolve_loop_bindings`). A source handing
        # any of its step over binds the element non-const (`auto&&`) so a
        # last-use sink can move it -- mirrors the consuming for-loop, which
        # excludes consumed vars from the const-ref binding.
        self.ctx.loop_binders.append(
            (gen, worth_const_ref(self.elem_type) and not gen.step_handover))
        self.decide_copies()

    def decide_copies(self) -> None:
        """The variable's copy verdict, over its conditions, every later
        clause and the element(s) -- asked again by a clause the settled
        body turns back to lending, as a `for`'s revert asks it."""
        gen = self.expr.generators[self.k]
        decide_copies_var(
            self.ctx, gen, gen.iterable,
            self.ctx.get_expr_type(gen.iterable),
            lambda: comp_live_region(_comp_clause_body(self.expr, self.k)),
            self.elem_type, handed_over=bool(gen.step_handover))


@dataclass
class _RouteFrame:
    """An analysis of `expr` now running and the step route it chose
    (`ExpressionAnalyzer.set_step_route`)."""
    expr: TpyExpr
    route: StepRoute | None = None
    chosen: bool = False


class _LambdaResultMismatch(SemanticError):
    """A lambda body whose type does not fit the slot's return type; a
    class-factory lambda rewords it in terms of the class the user wrote."""
    def __init__(self, message: str, loc: 'SourceLocation | None',
                 body_type: TpyType) -> None:
        super().__init__(message, loc)
        self.body_type = body_type


_COMPARE_OPS = ("==", "!=", "<", ">", "<=", ">=")
# The binary operators whose operand a pending number may be: typed per
# `_pending_binop_result` and resolved at the settle.
_PENDING_NUM_BINOPS = frozenset((*_COMPARE_OPS, "+", "-", "*", "//", "%", "&",
                                 "|", "^", "**", "<<", ">>", "div"))

# The container literals and comprehensions: typed as a whole from the slot
# they are analyzed for, their elements left open without a hint.
CONTAINER_KINDS: tuple[type, ...] = (
    TpyArrayLiteral, TpyDictLiteral, TpySetLiteral, TpyListComprehension,
    TpyDictComprehension, TpySetComprehension)

# The expressions whose analysis reads the slot they are analyzed for even
# when it has no hint: with none they take a default (a container's open
# element, an error for a lambda). An
# argument-less generic constructor (`generic_constructor_factory`) is one
# too. An f-string is not: it is a `str` at every slot.
SLOT_READER_KINDS: tuple[type, ...] = (
    *CONTAINER_KINDS, TpyLambda)

# The other shapes `_analyze_hinted_shape` types from a hint: unhinted,
# their analysis consults nothing (a name or dotted path is a function or
# class only at a callable slot, an and/or or a ternary joins under a hint
# only, a tuple takes per-element hints, a list repetition its element's).
HINTED_ONLY_KINDS: tuple[type, ...] = (
    TpyName, TpyFieldAccess, TpyBinOp, TpyIfExpr, TpyTupleLiteral,
    TpyListRepeat)

# Every shape `_analyze_hinted_shape` dispatches on.
HINTED_SHAPE_KINDS: tuple[type, ...] = (*SLOT_READER_KINDS,
                                        *HINTED_ONLY_KINDS)


def _carried(expr: TpyExpr) -> list[TpyExpr]:
    """The children of `expr` whose slot reads climb to it
    (`ExpressionAnalyzer.read_slot`): a call reads its slot only through
    its receiver, a lambda or generator expression is a body of its own."""
    if isinstance(expr, (TpyCall, TpyLambda, TpyGeneratorExpression)):
        return []
    if isinstance(expr, TpyMethodCall):
        return [expr.obj]
    return expr.children()


def _same_lambda_params(was: SlotHint | None, now: SlotHint | None) -> bool:
    """Whether a lambda met at slot `now` after `was` gets the same
    parameter types: its body reads the same names, only its result's
    slot differs."""
    if was is None or now is None:
        return False
    a, b = peel_value(was.shape)[0], peel_value(now.shape)[0]
    return (isinstance(a, CallableType) and isinstance(b, CallableType)
            and a.param_types == b.param_types)


def _lambda_open_result(slot: SlotHint) -> bool | None:
    """How a lambda meets callable slot `slot`: None when a parameter type
    is still open (there is nothing for its parameter to take), else
    whether its result is open -- left to the body, as a callee's type
    parameter there is."""
    shape = slot.shape
    assert isinstance(shape, CallableType)
    open_ = set(slot.open_params)
    if any(contains_type_param(p, open_) for p in shape.param_types):
        return None
    return contains_type_param(shape.return_type, open_)


def _owns_analyzed(node: TpyExpr) -> bool:
    """Whether the analysis of `node` built something of its own: a call
    macro's expansion, a generator expression's function."""
    if isinstance(node, (TpyCall, TpyMethodCall)):
        return node.macro_expansion is not None
    return (isinstance(node, TpyGeneratorExpression)
            and node.frame_func is not None)


def _all_children(expr: TpyExpr) -> list[TpyExpr]:
    """Every child of `expr`, a lambda's body included."""
    if isinstance(expr, TpyLambda):
        return [expr.body]
    return expr.children()


def _use_as_part_of(parent: TpyExpr, child: TpyExpr) -> str:
    """How `parent` uses its operand `child`, for a diagnostic."""
    if isinstance(parent, TpyMethodCall):
        return (f"the receiver of '.{parent.method}()'" if parent.obj is child
                else f"an argument to '.{parent.method}()'")
    if isinstance(parent, TpyCall):
        name = parent.maybe_func_name
        return f"an argument to '{name}()'" if name else "a call argument"
    if isinstance(parent, TpyArrayLiteral):
        return "a list element"
    if isinstance(parent, TpyListRepeat):
        return ("a list repetition count" if parent.count is child
                else "a list element")
    if isinstance(parent, TpySetLiteral):
        return "a set element"
    if isinstance(parent, TpyTupleLiteral):
        return "a tuple element"
    if isinstance(parent, TpyDictLiteral):
        return ("a dict key" if any(k is child for k in parent.keys)
                else "a dict value")
    if isinstance(parent, TpyIfExpr):
        return ("a conditional expression's test" if parent.condition is child
                else "a conditional expression arm")
    if isinstance(parent, TpyNamedExpr):
        return "the value of ':='"
    if isinstance(parent, (TpyListComprehension, TpySetComprehension,
                           TpyDictComprehension, TpyGeneratorExpression)):
        return "a comprehension"
    if isinstance(parent, TpySubscript):
        return ("a subscript key" if parent.index is child
                else "a subscripted value")
    if isinstance(parent, TpyBinOp):
        return f"an operand of '{op_spelling(parent.op)}'"
    if isinstance(parent, TpyUnaryOp):
        return f"an operand of '{op_spelling(parent.op)}'"
    if isinstance(parent, (TpyFString, TpyFStringValue)):
        return "a formatted value of an f-string"
    return "this use"


def _narrows(branch: Branch, on_true: bool) -> bool:
    """`narrows_past_literal` over one path of a test."""
    return narrows_past_literal(branch.proven_types(on_true))



def _expected_of(hint: SlotHint | None) -> TpyType | None:
    """The type a container literal's element is checked against under
    `hint`: none where a position is still open, which only types the
    element's closed parts."""
    return hint.type if hint is not None else None

class ExpressionAnalyzer:
    """Core expression analysis."""

    def __init__(
        self,
        ctx: SemanticContext,
        type_ops: TypeOperations,
        operators: OperatorResolver,
        protocols: ProtocolChecker,
        compat: TypeCompatibility,
        narrowing: NarrowingTracker,
        calls: CallAnalyzer,
        methods: MethodAnalyzer,
    ):
        self.ctx = ctx
        self.type_ops = type_ops
        self.operators = operators
        self.protocols = protocols
        self.compat = compat
        self.narrowing = narrowing
        self.calls = calls
        self.methods = methods
        self.scopes: ScopeTracker | None = None
        # Set after construction, as the statement analyzer is.
        self.pend: PendingNums
        self.init: InitTracker
        # A rebinding walrus analyzes its binding statement here.
        self.stmts: StatementAnalyzer
        # The expressions whose analysis is open, innermost last: what a
        # forced pending read is part of (`describe_pending_use`).
        self._expr_stack: list[TpyExpr] = []
        # The node whose slot step runs now (`reenter`): its own analysis
        # runs again, every node below it is met through its record.
        self._stepping: TpyExpr | None = None
        # The analyses running now, innermost last, each with the step route
        # it chose (`set_step_route`), carried into its record.
        self._route_frames: list[_RouteFrame] = []
        # Per node, the TRUE / FALSE paths of an `and` / `or` / `not` /
        # ternary / chained comparison its analysis just recorded, for
        # `branch_states` to take (with the function state they belong to: a
        # trial scope replaces it); cleared when the node's analysis starts.
        self._branches: IdentityMap = IdentityMap()
        ctx.probe_step_commits = self._top_step_commits
        self.describe_statement_use: Callable[[TpyExpr | None], str] = (
            lambda _e=None: "this use")

    def set_scopes(self, scopes: ScopeTracker) -> None:
        """Set scope tracker (available once StatementAnalyzer is created)."""
        self.scopes = scopes
        self.truth = TruthBuilder(self)

    def _resolve_literal_type(self, t: TpyType) -> TpyType:
        """Replace IntLiteralType/FloatLiteralType with concrete types for display."""
        if isinstance(t, IntLiteralType):
            return self.ctx.default_int_type
        if isinstance(t, FloatLiteralType):
            return FLOAT
        if isinstance(t, TupleType):
            resolved = tuple(self._resolve_literal_type(e) for e in t.element_types)
            if resolved != t.element_types:
                return TupleType(resolved)
        if isinstance(t, PendingListType):
            resolved_elem = self._resolve_literal_type(t.element_type)
            if resolved_elem is not t.element_type:
                return PendingListType(resolved_elem, t.size, t.literal_id)
        return t

    def _user_type_name(self, t: TpyType) -> str:
        """User-facing type name for error messages (resolves literal types)."""
        return str(self._resolve_literal_type(t))

    def analyze_call_arg(
        self, arg: TpyExpr,
        hint: 'SlotHint | TpyType | None' = None,
    ) -> TpyType:
        """Analyze one call argument, transparently handling `*xs` unpack.

        Every call-argument pre-analyzer (generic inference, overload
        probing, vararg packing -- in both `calls.py` and `methods.py`)
        must route args through here rather than `analyze_expr` directly:
        a `TpyStarUnpack` carries no expression-type semantics of its own,
        so feeding it to the structural analyzer hits the catch-all
        "Unknown expression type" error. For a `*container` arg this
        returns the container's element type (the value an individual
        positional arg would have contributed); for everything else it
        is `analyze_expr[_with_hint]`. No `hint` (None) keeps the enclosing
        call's hint in force.
        """
        if isinstance(arg, TpyStarUnpack):
            return self._unpack_star_element_type(arg, SlotHint.of(hint))
        return self.analyze_expr_with_hint(arg, hint)

    def analyze_at_slot(self, value: TpyExpr,
                        hint: 'SlotHint | TpyType | None',
                        coercion_ctx: CoercionContext) -> TpyType:
        """`analyze_expr_with_hint` for a value its caller then COERCES to
        the declared slot the hint spells (an argument of a resolved callee,
        a return or yield value, an annotated binding, a store). When the
        slot is a typed container of numbers, a list literal whose element
        is not decided yet is handed over undecided: the coercion decides
        it (`TypeCompatibility._list_at_container`). A hint with no such
        promise -- an overload probe's -- leaves nothing open. A select
        or a tuple literal analyzed here hands the promise on to its
        operands and elements, which are the values the slot receives;
        `coercion_ctx` is the context that coercion runs under."""
        slot = SlotHint.of(hint)
        if slot is None:
            return self.analyze_expr(value)
        return self._analyze_expr_under_hint(value, slot, coercion_ctx)

    def analyze_arg_at_param(self, arg: TpyExpr, hint: SlotHint | TpyType,
                             declared: TpyType) -> TpyType:
        """`analyze_expr_with_hint` for an argument to one resolved callee.
        `declared` is the parameter's type as the callee spells it: at a
        numeric one that names no type parameter, a pending number passes
        and converts there once its function settles."""
        if receives_pending(declared):
            with self.pend.sink(arg):
                return self.analyze_expr_with_hint(arg, hint)
        # A protocol that says nothing about a list's elements leaves a
        # list literal's element open.
        with self.pend.list_sink(arg if self._element_blind(declared)
                                 else None):
            return self.analyze_at_slot(arg, hint, CoercionContext.ARG)

    def _element_blind(self, declared: TpyType | None) -> bool:
        """Whether `declared` is a protocol a list satisfies through
        methods that do not touch its element (`Sized`)."""
        t = bare_protocol_param(declared)
        if t is None:
            return False
        info = protocol_info_of(t)
        return (info is not None and not info.fields
                and protocol_is_elem_blind(self.ctx, info.methods))

    def _unpack_star_element_type(
        self, node: TpyStarUnpack, elem_hint: 'SlotHint | None',
    ) -> TpyType:
        """Element type of the container unpacked by `*node.expr`.

        `elem_hint`, when present, is the vararg parameter's element type;
        we lift it to `list[elem_hint]` so the inner container literal can
        resolve its own element type from context (mirrors the seeded-hint
        path other args get).

        Only directly-iterable lvalue containers (list / span / array) are
        accepted -- the same set the vararg-pack codegen can lower via
        `as_mut_span` (`star_source_element_type`; the owning-rvalue unpack
        gap is tracked in TODO.md).
        """
        inner_hint = elem_hint.map(make_list) if elem_hint is not None else None
        if inner_hint is not None:
            inner_type = self.analyze_expr_with_hint(node.expr, inner_hint)
        else:
            inner_type = self.analyze_expr(node.expr)
        if self.slot_was_read(node.expr):
            # The unpack is the argument; what it unpacks read the slot.
            self.ctx.slot_reads.add(node)
        elem = star_source_element_type(inner_type)
        if elem is None:
            raise self.ctx.error(
                f"Cannot unpack type "
                f"'{self._user_type_name(unwrap_ref_type(inner_type))}' "
                f"into *args", node)
        return elem

    def _concrete_generator_call(self, init: TpyExpr,
                                 iterator: TpyType) -> TpyType:
        """The type of a direct generator call: the concrete frame it builds
        (a non-copyable reference type, bound and aliased like a record),
        or `iterator` unchanged where the frame struct is not nameable from
        the call site -- a callee with static-protocol / Fn params (its
        struct takes call-site-deduced template args) or an overloaded
        generator."""
        fi = getattr(init, "resolved_function_info", None)
        it = unwrap_readonly(iterator)
        if (fi is None or not fi.is_generator
                or not isinstance(it, NominalType)
                or it.qualified_name() != qnames.ITERATOR):
            return iterator
        self._reject_frame_held_adapter(init, fi)
        for p in fi.params:
            pt = unwrap_readonly(unwrap_ref_type(p.type))
            if (is_protocol_type(pt) and not is_dyn_protocol(pt)) or is_fn_type(pt):
                return iterator
        owner = None
        if isinstance(init, TpyMethodCall):
            recv_inner = self.method_call_receiver_type(init)
            if recv_inner is None:
                return iterator
            owner = coro_struct_owner(
                fi.owning_type_qname, recv_inner,
                self.ctx.registry)
            # Inside a generic class's own body the owner's args are its
            # open parameters: the struct is spelled by the class template's
            # member context there, not from a call site.
            if any(contains_type_param(a) for a in owner.type_args
                   if isinstance(a, TpyType)):
                return iterator
        module_qual = (frame_module_qual(fi, self.ctx.module_name)
                       if owner is None else None)
        targs = getattr(init, "inferred_type_args", None)
        return make_concrete_gen(
            it, fi.frame_cpp_name, owner=owner,
            inferred_type_args=tuple(targs) if targs else None,
            module_qual=module_qual, fi=fi)

    def _reject_frame_held_adapter(self, call: TpyExpr,
                                   fi: 'FunctionInfo') -> None:
        """Inside a generator or coroutine body, a generator given a value
        for a @dynamic protocol parameter keeps the protocol view of it,
        which lives only until the next suspension, while the generator may
        live in the frame across it."""
        func = self.ctx.func.current_function
        if not (getattr(func, "is_generator", False)
                or getattr(func, "is_async", False)):
            return
        for p, arg in call_param_args(call):
            pt = unwrap_readonly(unwrap_ref_type(p.type))
            if not is_dyn_protocol(pt):
                continue
            while isinstance(arg, TpyCoerce):
                arg = arg.expr
            at = self.ctx.get_expr_type(arg)
            if at is not None and unwrap_readonly(unwrap_ref_type(
                    unwrap_own(at))) == pt:
                continue
            raise self.ctx.error(
                f"cannot pass this value to @dynamic protocol parameter "
                f"'{p.name}' of generator '{fi.name}' inside a generator or "
                f"async function: the '{pt}' view of it lasts only until the "
                f"next yield or await, and the generator may outlive that; "
                f"give '{fi.name}' a parameter of the concrete type, or bind "
                f"the value to a '{pt}'-typed parameter of this function",
                call)

    @contextmanager
    def _route_frame(self, expr: TpyExpr) -> Iterator['_RouteFrame']:
        """The frame of an analysis of `expr` now running, holding the step
        route it chooses (`set_step_route`)."""
        frame = _RouteFrame(expr)
        self._route_frames.append(frame)
        try:
            yield frame
        finally:
            self._route_frames.pop()

    def set_step_route(self, expr: TpyExpr, route: StepRoute | None) -> None:
        """The route the analysis of `expr` now running chose for its slot
        step (None: none, its step runs its analysis again), recorded with
        the analysis (`AnalysisRecord.route`) -- by every entry the analysis
        runs under (an entry may hand the node to another one). An analysis
        that runs outside the entry rule records no route."""
        for frame in self._route_frames:
            if frame.expr is expr:
                frame.route = route
                frame.chosen = True

    def note_analysis(self, expr: TpyExpr, typ: TpyType,
                      slot: SlotHint | None,
                      route: StepRoute | None = None) -> None:
        """Record that `expr` was analyzed to `typ` at `slot`, its slot step
        to take `route`: met again, it goes through `reenter`."""
        self.ctx.analysis_records[expr] = AnalysisRecord(
            typ, slot, self.ctx.at_probe_slot, route)
        record_after_expr(self.ctx, expr)

    def _top_step_commits(self) -> bool:
        """At an overload probe's slot, whether the step of the innermost
        expression under analysis writes its records (`commits`)."""
        return not self._expr_stack or self.commits(self._expr_stack[-1])

    @contextmanager
    def step_scope(self, node: 'TpyExpr | TpyStmt | None') -> Iterator[None]:
        """Run the step of `node` -- a call's receive -- as the innermost
        expression under analysis, whose openness says whether the step
        writes at a probe slot (`SemanticContext.slot_step_commits`)."""
        pushed = (isinstance(node, TpyExpr)
                  and (not self._expr_stack or self._expr_stack[-1] is not node))
        if pushed:
            self._expr_stack.append(node)
        try:
            yield
        finally:
            if pushed:
                self._expr_stack.pop()

    def reenter(self, expr: TpyExpr, slot: SlotHint | None,
                coercion_ctx: CoercionContext | None,
                rec: AnalysisRecord, hinted: bool) -> TpyType:
        """`expr`, analyzed once already (`rec`), met again at `slot`: a
        node whose analysis does not depend on its slot hands back what it
        returned; an open one (`is_open`) runs only its slot step there,
        its children met through their own records. A step met again at
        the slot it last decided for -- committed, or a probe again --
        decides nothing new. `hinted` says `slot` is the entry's own hint;
        an unhinted entry meets the hint in force. A decided node an
        earlier probe left in the tree is placed as a first analysis
        places it, once a step meeting it commits, and the settled types it
        alone decides are recorded again over the probe's."""
        typ = self._reenter(expr, slot, coercion_ctx, rec, hinted)
        if rec.at_probe_slot and self.ctx.slot_step_commits():
            record_after_expr(self.ctx, expr)
        return typ

    def _reenter(self, expr: TpyExpr, slot: SlotHint | None,
                 coercion_ctx: CoercionContext | None,
                 rec: AnalysisRecord, hinted: bool) -> TpyType:
        at_probe_slot = self.ctx.at_probe_slot
        if slot == rec.slot and (not rec.at_probe_slot or at_probe_slot):
            self._place_live_part(expr)
            return rec.typ
        if not self.is_open(expr):
            self._place_live_part(expr)
            return rec.typ
        with self.step_scope(expr), self._route_frame(expr) as frame:
            typ = self._slot_step(expr, slot, coercion_ctx, rec, hinted)
        self._drop_decided_literal(expr, rec.typ, typ)
        self.ctx.analysis_records[expr] = AnalysisRecord(
            typ, slot, at_probe_slot,
            frame.route if frame.chosen else rec.route)
        self._place_live_part(expr)
        return typ

    def commits(self, node: TpyExpr) -> bool:
        """Whether the analysis of `node` now writes the records its
        committed slot owns (ownership facts, copy warnings, borrow and
        mutation edges): not an open node under an overload probe, whose
        committed slot runs its step again (`at_probe_slot`). A carrier
        writes them where it is analyzed: its step runs only when a child
        changed its type; so does a call whose step keeps its record (one
        that inferred no type arguments, `_slot_step`)."""
        if not (self.ctx.at_probe_slot and self.is_open(node)):
            return True
        if isinstance(node, TpyCall) and not self.slot_typed_kind(node):
            return not self._infers_type_args(node)
        return self._is_carrier(node)

    def _infers_type_args(self, node: 'TpyCall | TpyMethodCall') -> bool:
        """Whether call `node` infers its callee's type arguments from its
        slot -- a generic function call, record construction or method call
        (`GenericCallRoute`, `GenericCtorRoute`, `GenericMethodRoute`), by
        the route its analysis now running chose or its record holds. A call
        macro's expansion is analyzed in its place."""
        if node.macro_expansion is not None:
            return False
        route: StepRoute | None = None
        for frame in reversed(self._route_frames):
            if frame.expr is node and frame.chosen:
                route = frame.route
                break
        else:
            rec = self.ctx.analysis_records.get(node)
            route = rec.route if rec is not None else None
        return isinstance(route, (GenericCallRoute, GenericCtorRoute,
                                  GenericMethodRoute))

    def is_open(self, expr: TpyExpr) -> bool:
        """Whether the analysis of `expr` depends on the slot it meets: a
        shape typed from its slot (`slot_typed_kind`), one whose analysis
        consulted the slot (`read_slot`), or one carrying an open child
        along the edges `read_slot` climbs."""
        if self.slot_typed_kind(expr) or expr in self.ctx.slot_reads:
            return True
        return any(self.is_open(c) for c in _carried(expr))

    def slot_typed_kind(self, expr: TpyExpr) -> bool:
        """Whether `expr` is a shape `_analyze_hinted_shape` types from the
        slot it is analyzed for (`HINTED_SHAPE_KINDS`, or an argument-less
        generic constructor)."""
        if not isinstance(expr, HINTED_SHAPE_KINDS):
            return generic_constructor_factory(self.ctx, expr) is not None
        if isinstance(expr, TpyBinOp):
            return expr.op in ("&&", "||")
        if isinstance(expr, (TpyName, TpyFieldAccess)):
            # A function or class its analysis typed as a callable value; a
            # name is otherwise a read of what it binds.
            return (getattr(expr, "is_function_ref", False)
                    or expr.factory_expansion is not None)
        return True

    def _slot_step(self, expr: TpyExpr, slot: SlotHint | None,
                   coercion_ctx: CoercionContext | None,
                   rec: AnalysisRecord, hinted: bool) -> TpyType:
        """The decision of open `expr` at `slot`, replacing the one it made
        at its earlier slot: its own analysis run again, every node below
        met through its record (the children that are open complete at
        their own slots first). A carrier -- a node open only through a
        child -- keeps its record when no child's completed type changed.
        A lambda is analyzed again whole: its slot decides what it is."""
        if self._reanalyzed_whole(expr):
            self.forget(expr, keep_analyzed=_same_lambda_params(
                rec.slot, slot))
            return self._run_analysis(expr, slot, coercion_ctx, hinted)
        # A call typed from its slot (an empty factory) decides it again.
        completes = not (isinstance(expr, TpyCall)
                         and self.slot_typed_kind(expr))
        if isinstance(expr, TpyCall) and completes:
            if not self._infers_type_args(expr):
                # A call chooses its callee once; only inferred type
                # arguments read the slot after that.
                return rec.typ
        elif self._is_carrier(expr) and not self._carried_changed(
                expr, slot, hinted):
            return rec.typ
        self._peel_step_coercions(expr)
        saved = self._stepping
        self._stepping = expr
        try:
            typ = (self._complete_call(expr, rec.route, slot, hinted)
                   if completes else None)
            if typ is not None:
                return typ
            return self._run_analysis(expr, slot, coercion_ctx, hinted)
        finally:
            self._stepping = saved

    def _peel_step_coercions(self, expr: TpyExpr) -> None:
        """Take off the coercions an earlier step of `expr` placed on its
        children (`peel_coercions`: a select's arms, a literal's elements):
        the step decides them anew, replacing them. A call's arguments are
        its commit's, which lays them out again from what was written,
        peeled the same way (`source_view`)."""
        if isinstance(expr, (TpyCall, TpyMethodCall)):
            if isinstance(getattr(expr, "call_type", None),
                          PENDING_CONTAINER_TYPES):
                # An empty factory's record spelled as its type: decided anew.
                expr.call_type = None
            return
        for f in dc_fields(expr):
            value = getattr(expr, f.name)
            if isinstance(value, TpyCoerce):
                self._cancel_peeled(value)
                setattr(expr, f.name, peel_coercions(value))
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, TpyCoerce):
                        self._cancel_peeled(item)
                        value[i] = peel_coercions(item)

    def _cancel_peeled(self, coerce: TpyCoerce) -> None:
        """A pending placeholder among the coercions a step peels resolves
        to nothing: the step re-places its own."""
        node: TpyExpr = coerce
        while isinstance(node, TpyCoerce) and node.by_step:
            if node.coercion is PENDING_NUM_COERCION:
                self.pend.cancel(node)
            node = node.expr

    def _run_analysis(self, expr: TpyExpr, slot: SlotHint | None,
                      coercion_ctx: CoercionContext | None,
                      hinted: bool) -> TpyType:
        """The analysis an entry at `slot` runs (`analyze_expr`,
        `_analyze_expr_under_hint`), without the record check."""
        if not hinted or slot is None:
            return self._first_analysis(expr, slot)
        return self._analyze_expr_under_hint_raw(expr, slot, coercion_ctx)

    def _is_carrier(self, expr: TpyExpr) -> bool:
        """A node open only through the children it carries: its own
        analysis neither types it from the slot nor consulted it. A call
        may have read its slot itself (an inferred or overloaded callee),
        except a method call that infers no type arguments
        (`_infers_type_args`), open through its receiver."""
        if self.slot_typed_kind(expr) or isinstance(expr, TpyCall):
            return False
        if isinstance(expr, TpyMethodCall):
            return not self._infers_type_args(expr)
        return True

    def _carried_changed(self, expr: TpyExpr, slot: SlotHint | None,
                         hinted: bool) -> bool:
        """Complete the open children `expr` carries at the slot they meet
        under it; whether any completed to another type than it had."""
        scope = (self.ctx.slot_hint_scope(slot.map(unwrap_ref_type))
                 if hinted and slot is not None else nullcontext())
        changed = False
        with scope:
            for child in _carried(expr):
                crec = self.ctx.analysis_records.get(child)
                if crec is None or not self.is_open(child):
                    continue
                after = self.analyze_expr(child, pending_gate=False)
                changed = changed or after != crec.typ
        return changed

    @staticmethod
    def _reanalyzed_whole(expr: TpyExpr) -> bool:
        """A lambda: its slot gives its parameters their types, so meeting
        another slot analyzes its body again (`_slot_step`). A class used
        as a factory and a call macro expand into nodes of their own at
        each slot."""
        return isinstance(expr, TpyLambda)

    def forget(self, expr: TpyExpr, *, keep_analyzed: bool = False) -> None:
        """Drop the analysis records of `expr` and everything below it,
        for an analysis of the whole again. `keep_analyzed`: a node below
        owning what its analysis built (`_owns_analyzed`) keeps its record,
        so the analysis meets what it built again rather than building it
        anew."""
        records = self.ctx.analysis_records
        stack = [expr]
        while stack:
            node = stack.pop()
            if keep_analyzed and node is not expr and _owns_analyzed(node):
                continue
            if node in records:
                del records[node]
            stack.extend(_all_children(node))

    def read_slot(self, node: TpyExpr) -> None:
        """Record that the analysis of `node` consulted the slot it is
        analyzed for -- read its hint, or found none and took what an absent
        hint gives -- and so did the analysis of each expression holding
        it, up to the argument of the innermost call: a call reads its own
        slot only through a reader of its own, or through its receiver,
        whose type is the method's (`sink(make().ident())` takes `make`'s
        type arguments from `sink`'s parameter). A node not under analysis
        (a synthesized stand-in) speaks for the one that is."""
        reads = self.ctx.slot_reads
        reads.add(node)
        stack = self._expr_stack
        at = next((i for i in range(len(stack) - 1, -1, -1)
                   if stack[i] is node), None)
        if at is None and stack:
            at = len(stack) - 1
            reads.add(stack[at])
        child = stack[at] if at is not None else node
        for parent in reversed(stack[:at or 0]):
            if (isinstance(parent, TpyCall)
                    or (isinstance(parent, TpyMethodCall)
                        and child is not parent.obj)):
                break
            reads.add(parent)
            child = parent

    def slot_was_read(self, node: TpyExpr) -> bool:
        """Whether the analysis of `node` consulted its slot (`read_slot`)."""
        return node in self.ctx.slot_reads

    def slot_hint_for(self, node: TpyExpr) -> SlotHint | None:
        """The hint `node` is analyzed under (`SemanticContext.slot_hint_at`),
        read by the analysis of `node` itself."""
        self.read_slot(node)
        return self.ctx.slot_hint_at(node)

    def type_hint_for(self, node: TpyExpr) -> TpyType | None:
        """The type of the hint in force (`SemanticContext.expr_type_hint`),
        read by the analysis of `node`."""
        self.read_slot(node)
        return self.ctx.expr_type_hint

    def type_hint_here(self) -> TpyType | None:
        """`type_hint_for` the expression under analysis."""
        if self._expr_stack:
            self.read_slot(self._expr_stack[-1])
        return self.ctx.expr_type_hint

    def analyze_expr(self, expr: TpyExpr, *,
                     pending_gate: bool = True) -> TpyType:
        """Analyze an expression and return its type.

        A pending numeric type (`tpyc/sema/pending_num.py`) reaches only
        the consumer that asked for one, by naming the node it analyzes
        (`PendingNums.sink`); any other gets the local settled first --
        except a carrier's step meeting its open child again
        (`_carried_changed`, `pending_gate=False`), which only compares
        the child's completed type.

        The entry rule runs here and the first analysis is one call below
        it: a left-deep operand chain recurses through this entry once per
        level, so each frame added on the way costs nesting depth."""
        self._expr_stack.append(expr)
        # A path record is the analysis's own: one this analysis does not
        # make (a re-entry met through the record) is not reused.
        self._branches.pop(expr, None)
        try:
            own = self.ctx.slot_hint_at(expr)
            rec = self.ctx.analysis_records.get(expr)
            if rec is not None:
                typ = self.reenter(expr, own, None, rec, hinted=False)
            else:
                with self._route_frame(expr) as frame:
                    typ = self._first_analysis(expr, own)
                self.note_analysis(expr, typ, own, frame.route)
                self._place_live_part(expr)
            if any(n is expr for n in self.ctx.truth_leaves):
                # A condition's leaf is tested where it is analyzed, inside
                # the narrowing its operands apply.
                self.truth.commit(expr, expr, typ)
        finally:
            self._expr_stack.pop()
        return self._pending_gate(expr, typ) if pending_gate else typ

    def _warn_frame_held_copies(self, call: 'TpyCall | TpyMethodCall') -> None:
        """A generator / coroutine factory's frame keeps its arguments past
        the statement, so an argument that is a borrow-declared call stamped
        a fresh value is copied into the frame (hoisted into a local it
        holds): an owning sink, reported as one, at the parameter's place
        where the parameter itself takes nothing over."""
        fi = call.resolved_function_info
        if fi is None or not (fi.is_async or frame_factory_callee(fi)):
            return
        for i, arg in written_operands(call, fi.params):
            if fi.params[i].is_variadic:
                # The pack copies its elements, unasked.
                continue
            if warn_value_call_binding(self.ctx, arg,
                                       f"the frame of '{fi.name}(...)'"):
                take(self.compat, param_boundary(call, i), arg,
                     OwnType(unwrap_readonly(unwrap_ref_type(
                         self.ctx.get_expr_type(arg)))), stands=False)

    def _pending_gate(self, expr: TpyExpr, typ: TpyType,
                      slot: SlotHint | None = None) -> TpyType:
        """The forcing chokepoint of both expression entry points. The pass
        is keyed on node identity: a consumer that re-analyzes a copy or a
        rewrite of the node it named loses the pass and settles the local.
        `slot` is the declared slot the node's value is then coerced to
        (`analyze_at_slot`), None for any other analysis.

        The gate is the consumer's read of `expr`, part of its body: it
        settles what it settles whatever slot the consumer meets."""
        with self.ctx.probe_slot_scope(False):
            return self._pending_gate_at(expr, typ, slot)

    def _pending_gate_at(self, expr: TpyExpr, typ: TpyType,
                         slot: SlotHint | None) -> TpyType:
        lc = self.pend.container_cells(typ)
        if lc is not None:
            return self._cell_container_gate(expr, typ, lc, slot)
        if not is_pending_num(typ):
            if value_leaves(typ):
                return self._pending_composite_gate(expr, typ)
            return typ
        # An element read is a reference to its storage, settled or not.
        wrap = make_ref if isinstance(typ, RefType) else (lambda t: t)
        current = self.pend.current(typ)
        if current is not typ:
            current = wrap(current)
            self.ctx.set_expr_type(expr, current)
            return current
        if self.ctx.pending_ok_node is expr:
            return typ
        forced = wrap(self.pend.force(expr, typ))
        self.ctx.set_expr_type(expr, forced)
        return forced

    def _probe_keeps_open(
            self, expr: TpyExpr,
            *parts: tuple[TpyType, SlotHint | None]) -> bool:
        """Whether written dict or set literal `expr`, analyzed at a probe
        with `parts` (each part's type and slot), keeps its record open as
        the literal it is written as -- its numbers the literals written,
        as a list literal's always are -- for the slot step to decide: when
        an open part (a declaration's `_`, a generic callee's type
        parameter being inferred) holds a wide int literal, which the
        binding then widens and warns about as the unannotated binding does
        (`set[_] = {5000000000}`); or, with no declared part, when it meets
        the probe of a call whose candidates all declare its parameter
        plainly (`OpenCallArgs.declares_plainly`), a pure type decision
        there."""
        if not self.ctx.at_probe_slot or self.ctx.trial_depth:
            return False
        if any(h is not None and not h.is_closed and self._holds_wide_literal(t)
               for t, h in parts):
            return True
        if (any(h is not None and h.is_declared for _, h in parts)
                or not is_body_like_scope(self.ctx.func.current_function)):
            return False
        scope = self.ctx.call_scope_of_node(expr)
        return scope is not None and scope.declares_plainly(expr)

    def _holds_wide_literal(self, t: TpyType) -> bool:
        """Whether `t` holds an int literal the default int does not fit."""
        if isinstance(t, IntLiteralType):
            return self.ctx.default_int_for_literal(t) != self.ctx.default_int_type
        return any(self._holds_wide_literal(inner) for inner in t.inner_types())

    def _new_literal_id(self) -> int:
        literal_id = self.ctx.literal_counter
        self.ctx.literal_counter += 1
        return literal_id

    def literal_id_for(self, expr: TpyExpr) -> int:
        """The id of the record of container literal `expr`: the one its
        analysis made already when the node meets another slot -- its slot
        step decides that record, it makes no second one -- else a new
        one."""
        own = self.ctx.own_literal_id(expr)
        return own if own is not None else self._new_literal_id()

    def keep_literal(self, info: 'ContainerLiteralInfo') -> None:
        """Register container literal record `info` for resolution; when
        its id names its node's record already (`literal_id_for`), that
        record takes what the analysis decides (`_LITERAL_ANALYSIS_FIELDS`)
        and keeps what its uses recorded since."""
        old = self.ctx.container_literals.get(info.literal_id)
        if old is not None and type(old) is type(info) and old is not info:
            for name in (*old.PART_FIELDS, *_LITERAL_ANALYSIS_FIELDS):
                if hasattr(info, name):
                    setattr(old, name, getattr(info, name))
            if getattr(info, "is_mutated", False):
                old.is_mutated = True
        else:
            self.ctx.container_literals[info.literal_id] = info
        if info.literal_id not in self.ctx.func.pending_resolutions:
            self.ctx.func.pending_resolutions.append(info.literal_id)

    def _drop_decided_literal(self, expr: TpyExpr, before: TpyType,
                              after: TpyType) -> None:
        """A slot step that typed container literal `expr` without the
        pending record its earlier slot gave it (`before`): the slot
        decided it, and the record resolves nothing."""
        lid = self.ctx.own_literal_id(expr, before)
        if (lid is not None and self.ctx.own_literal_id(expr, after) != lid
                and lid in self.ctx.func.pending_resolutions):
            self.ctx.func.pending_resolutions.remove(lid)

    def _pending_composite_gate(self, expr: TpyExpr,
                                typ: TpyType) -> TpyType:
        """The gate for a value that holds pending numbers inside it (a
        tuple read from a list whose leaves cells decide): it reaches a
        consumer that named the node as one taking a pending number or an
        undecided list element (print, a tuple unpack, the receiver of a
        subscript reading one member, a comparison operand); any other gets
        every number in it settled first."""
        if any(not self.pend.settled_all(leaf)
               for leaf in value_leaves(typ)):
            if (expr is self.ctx.pending_ok_node
                    or expr is self.ctx.pending_list_ok_node):
                return typ
        return self.pend.force_value(expr, typ,
                                     self.describe_pending_use(expr))

    def _cell_container_gate(self, expr: TpyExpr, typ: TpyType,
                             lc: ContainerCells,
                             slot: SlotHint | None) -> TpyType:
        """The gate for a container literal -- a list, a dict, a set,
        written or seeded -- whose cells decide its leaves: a consumer that
        named the node (`PendingNums.list_sink`) sees the leaves undecided,
        as does a slot declared as a typed container, whose coercion
        decides them (`TypeCompatibility._list_at_container`); any other
        gets them settled first, as a use that needs the type now. A read
        of an empty container recorded before its cells were born comes
        out as the cells have it."""
        if (not lc.settled and self.ctx.pending_list_ok_node is not expr
                and not any(n is expr for n in self.ctx.truth_ok_node)):
            scope = self.ctx.call_scope_of_node(expr)
            if scope is not None and scope.hands_over(expr):
                # An argument of a call whose candidates are scored, or
                # whose type parameters are inferred: its leaves stay open
                # until a parameter decides them.
                if not self.ctx.trial_depth:
                    scope.hand_over(expr, lc.cells)
                return self.pend.adaptive_view(typ, lc)
            if self._awaits_container(slot, lc.tree):
                if not self.ctx.trial_depth:
                    self.ctx.func.awaiting_container.extend(
                        (c.cid, expr) for c in lc.cells)
                return typ
            self.pend.force_list(expr, typ, lc,
                                 self.describe_pending_use(expr))
        known = self.pend.as_known(typ, lc)
        if (lc.settled and self.ctx.pending_list_ok_node is not expr
                and not self._awaits_container(slot, lc.tree)
                and not (slot is not None and slot.is_declared
                         and pairs_as(lc.tree, unwrap_qualifiers(slot.type)))):
            # A settled container reaches a consumer that did not name it
            # at its settled form; one that named the node, or a declared
            # container slot, keeps the record its cells are found by.
            known = self.pend.settled_form(typ, lc)
        if known is not typ:
            self.ctx.set_expr_type(expr, known)
        return known

    def _check_needle_at(self, taker: FunctionInfo, needle: TpyType,
                         expr: TpyBinOp) -> None:
        """The needle of `expr` at the one `__contains__` it can reach,
        which no ranking took: a type parameter it binds and whose bound it
        misses is refused as that bound, a needle that does not convert by
        the conversion to the parameter.
        `__contains__` takes `readonly[K]` (the key is only looked up), so
        the bare key type is what the needle is compared with."""
        param_type = unwrap_ref_type(unwrap_readonly(taker.params[0].type))
        if taker.type_params:
            inferred = self.type_ops.infer_type_params_for_function(
                taker, [needle], slots=[0], check_bounds=False)
            # Declaring the member does not make the membership compile
            # (BUGS.md#generic-contains-needle-typed-as-type-param), so the
            # bound is stated without the remedy.
            missed = (type_param_bound_error(
                inferred, taker.type_param_bounds or {}, taker.name,
                self.protocols, remedy=False) if inferred else None)
            if missed is not None:
                raise self.ctx.error(missed, expr)
        self.compat.check_type_compatible(
            needle, param_type, f"membership test (expected {param_type})",
            loc=expr.loc, boundary=boundary_of(expr, "left"))

    def resolve_implicit_dunder(self, overloads: list[FunctionInfo],
                                owner_type: TpyType,
                                arg_types: list[TpyType],
                                readonly_receiver: bool, name: str,
                                err_node: TpyExpr) -> ImplicitDunderPick:
        """Rank dunder set `overloads` for a call the program makes with no
        source spelling -- `x in h` (`h.__contains__(x)`), `with` /
        `async with` (`__enter__()` / `__aenter__()`), `async for`
        (`__aiter__()`, `__anext__()`) -- on a receiver of `owner_type` at
        `arg_types`, as the explicit method call ranks it: the set at the
        receiver's type args. A variant whose class-shadowed bound the
        receiver misses is not applicable; when it is the one the call
        would run, it is refused naming the bound. A genuine tie is the
        call's ambiguity error."""
        # Drop int-kind type args (e.g. N in Array[T, N]): no dunder
        # parameter spells one.
        type_subst = {
            k: v for k, v in self.type_ops.build_type_substitution(owner_type).items()
            if isinstance(v, TpyType)
        }
        applicable = self.operators.applicable_overloads(
            overloads, owner_type, type_subst)

        def rank(ms: list[FunctionInfo], tie_raises: bool = True
                 ) -> ImplicitDunderPick:
            return self._rank_implicit_dunder(
                ms, type_subst, arg_types, readonly_receiver, name, err_node,
                tie_raises=tie_raises)

        pick = rank(applicable)
        if pick.original is None:
            # A tie over the whole set names no one variant to refuse.
            self.operators.refuse_bound_kept_out(
                overloads, applicable, owner_type,
                lambda ms: (None if (o := rank(ms, False).original) is None
                            else (o, type_subst)),
                err_node)
        return pick

    def _rank_implicit_dunder(self, overloads: list[FunctionInfo],
                              type_subst: dict[str, TpyType],
                              arg_types: list[TpyType],
                              readonly_receiver: bool, name: str,
                              err_node: TpyExpr, *, tie_raises: bool = True
                              ) -> ImplicitDunderPick:
        """`resolve_implicit_dunder`'s ranking of `overloads`; a tie is
        the call's ambiguity error, or no winner when not `tie_raises`."""
        candidates = [
            self.type_ops.substitute_method_type_params(m, type_subst)
            if type_subst else m
            for m in overloads
        ]
        try:
            matched = self.calls.ranking().resolve(
                candidates, arg_types, is_readonly_receiver=readonly_receiver)
        except OverloadAmbiguityError as e:
            if not tie_raises:
                return ImplicitDunderPick(candidates, type_subst, None, None)
            raise self.ctx.ambiguity_error(
                self.compat.ambiguous_overload_text(name, e.candidates),
                err_node)
        original = (overloads[candidates.index(matched)]
                    if matched is not None else None)
        return ImplicitDunderPick(candidates, type_subst, matched, original)

    def _contains_leaf(self, haystack: TpyType, operand: TpyExpr,
                       operand_type: TpyType) -> PendingNumType | None:
        """The pending leaf the operand of `in` is passed at when the
        haystack is a container whose cells are still open at the part it
        is looked up at (`membership_step`, `PendingNums.lookup_leaf`, as
        for a method's part argument); an operand the part does not hold
        decided the haystack first (`PendingNums.lookup_decides`)."""
        lc = self.pend.container_cells(haystack)
        return self.pend.lookup_leaf(lc, self.membership_step(lc), operand,
                                     operand_type)

    def membership_step(self, lc: ContainerCells | None) -> str | None:
        """The part of cell container `lc` the operand of `in` is looked
        up at: the one its stub's `__contains__` names, or with no
        `__contains__` naming no part (a sequence's, which compares any
        needle) the one its `__iter__` yields, which `in` then compares the
        operand with (a list's element)."""
        if lc is None:
            return None
        if container_calls(self.ctx, lc.tree, "__contains__", 1):
            step = self.lookup_step(lc, "__contains__")
            if step is not None:
                return step
        return iterated_step(self.ctx, lc.tree)

    def decide_for_lookup(self, container: TpyExpr, t: TpyType,
                          step: str | None, operand_type: TpyType,
                          what: str | None = None) -> TpyType:
        """Container `container`, of type `t`, decided first when the
        value looked up at its part `step` is one that part does not hold
        (`PendingNums.lookup_decides`); otherwise `t` as it is. `what`
        names the use for a later store's diagnostic (by default the
        expression holding `container`)."""
        lc = self.pend.container_cells(t)
        if (lc is None or lc.settled or step is None
                or not self.pend.lookup_decides(lc, step, operand_type)):
            return t
        t = self.pend.force_list(
            container, t, lc,
            what if what is not None else self.describe_pending_use(container))
        self.ctx.set_expr_type(container, t)
        return t

    def lookup_step(self, lc: ContainerCells | None,
                    dunder: str) -> str | None:
        """The part of cell container `lc` its one-argument `dunder` takes
        its argument at, when the stub declares an effect for it (`in`'s
        `__contains__`, `del`'s `__delitem__`); None when the call names no
        part (a list's index) or declares nothing."""
        cc = (container_call(self.ctx, lc.tree, dunder, 1)
              if lc is not None else None)
        if (cc is None or cc.effect is None or cc.roles[0] is None
                or cc.roles[0][0] is not Role.PART):
            return None
        return cc.roles[0][1]

    def _awaits_container(self, slot: SlotHint | None,
                          node: TpyType | type = PendingListType) -> bool:
        """Whether `slot`, the declared slot a value is then coerced to,
        holds a typed container of numbers a container literal of tree
        node `node`'s kind meets (`PendingNums.slot_containers`): that
        coercion decides its leaves."""
        return (slot is not None and slot.is_declared and not slot.is_fill
                and bool(self.pend.slot_containers(slot.type, None, node)))

    def describe_pending_use(self, expr: TpyExpr) -> str:
        """What the consumer of `expr` uses it as, for the diagnostic of a
        later store the use keeps from widening the local: the innermost
        expression under analysis that holds `expr`, else the statement."""
        for parent in reversed(self._expr_stack):
            if parent is expr:
                continue
            return _use_as_part_of(parent, expr)
        return self.describe_statement_use(expr)

    def analyze_call_like(self, expr: 'TpyCall | TpyMethodCall') -> TpyType:
        """The analysis of a call or a method call (the dispatch arm of
        `_first_analysis`)."""
        # Cleared first: a slot step that raises must not leave the
        # previous resolution's verdict on the node.
        expr.result_form = ResultForm.NOT_DECLARED
        raw = self.calls.analyze_raw_call(expr)
        # A resolver site has become the call it answered, possibly of the
        # other kind: the result is that call's.
        typ = (self._call_result(expr, raw) if isinstance(expr, TpyCall)
               else self._method_call_result(expr, raw))
        self._settle_unreceived_args(expr)
        self.calls.commit_unpicked_writes(expr)
        return typ

    def _first_analysis(self, expr: TpyExpr,
                        own: SlotHint | None = None) -> TpyType:
        """The analysis of `expr` under `own`, the hint in force: its
        children's analyses, then its own decision. Runs once per node;
        again only as the node's own slot step (`reenter`), where every node
        below it is met through its record."""
        if own is not None and own.is_fill and self._fill_types(expr):
            # What the literal or empty constructor leaves open -- its
            # empty element types, its float literals' width -- is filled
            # from the overload's declared parameter type, which converts
            # none of its ints: the same typing an inferred local's type
            # gives.
            self.read_slot(expr)
            return self._analyze_expr_under_hint(expr, own.as_local())
        if (_ASSERT_ANALYZED_ONCE and self._stepping is not expr
                and not self.ctx.trial_depth
                and expr in self.ctx.analysis_records):
            raise AssertionError(
                f"Internal error: the expression at line "
                f"{getattr(expr.loc, 'line', None)} is analyzed twice")
        if (isinstance(expr, SLOT_READER_KINDS)
                or generic_constructor_factory(self.ctx, expr) is not None):
            self.read_slot(expr)
        if is_property_getter_read(expr):
            # A property read BECAME its getter call at the end of its own
            # analysis, and bodies re-analyse expressions (a lambda body
            # under an overload dry-run, an overload's argument from its
            # probe to the winner). The getter is pruned
            # from the record's method table, so re-running METHOD resolution
            # would reject a read that already resolved.
            # It is re-RESOLVED rather than read back: the become is
            # permanent while a `trial_scope` rolls the type table back, so
            # the recorded type is not there on every second pass. The probe
            # node carries the same receiver and name the first pass saw, so
            # the read resolves through exactly the path that typed it.
            probe = TpyFieldAccess(obj=expr.obj, field=expr.method,
                                   loc=expr.loc)
            typ = self._analyze_field_access(probe)
            # STAMP it: a trial scope rolls the table back, so returning the
            # type without recording it leaves the read untyped for every
            # consumer downstream of the winning candidate's re-analysis --
            # which is what cost the lambda-under-dispatch position. The
            # probe is a throwaway; this node is the one that lowers.
            self.ctx.set_expr_type(expr, typ)
            return typ
        if isinstance(expr, TpyIntLiteral):
            typ = IntLiteralType(expr.value)
        elif isinstance(expr, TpyFloatLiteral):
            typ = FloatLiteralType(expr.value)
        elif isinstance(expr, TpyStrLiteral):
            # String literals are always str type (including single-char)
            # char type is only used when explicitly annotated or from string indexing
            typ = STR
        elif isinstance(expr, TpyBytesLiteral):
            typ = BYTES
        elif isinstance(expr, TpyBoolLiteral):
            typ = BOOL
        elif isinstance(expr, TpyNoneLiteral):
            typ = NONE
        elif isinstance(expr, TpyName):
            typ = self._analyze_name(expr)
        elif isinstance(expr, TpyBinOp):
            typ = self._analyze_binop(expr)
        elif isinstance(expr, TpyChainedCompare):
            typ = self._analyze_chained_compare(expr)
        elif isinstance(expr, TpyUnaryOp):
            typ = self._analyze_unaryop(expr)
        elif isinstance(expr, (TpyCall, TpyMethodCall)):
            typ = self.analyze_call_like(expr)
        elif isinstance(expr, TpyFieldAccess):
            typ = self._analyze_field_access(expr)
        elif isinstance(expr, TpyArrayLiteral):
            typ = self._analyze_array_literal(expr)
        elif isinstance(expr, TpyTupleLiteral):
            typ = self._analyze_tuple_literal(expr)
        elif isinstance(expr, TpyDictLiteral):
            typ = self._analyze_dict_literal(expr)
        elif isinstance(expr, TpySetLiteral):
            typ = self._analyze_set_literal(expr)
        elif isinstance(expr, TpyListRepeat):
            typ = self._analyze_list_repeat(expr)
        elif isinstance(expr, TpyListComprehension):
            typ = self._analyze_list_comprehension(expr)
        elif isinstance(expr, TpyDictComprehension):
            typ = self._analyze_dict_comprehension(expr)
        elif isinstance(expr, TpySetComprehension):
            typ = self._analyze_set_comprehension(expr)
        elif isinstance(expr, TpyGeneratorExpression):
            typ = self._analyze_generator_expression(expr)
        elif isinstance(expr, TpySubscript):
            typ = self._analyze_subscript(expr)
        elif isinstance(expr, TpyFString):
            typ = self._analyze_fstring(expr)
        elif isinstance(expr, TpyIfExpr):
            typ = self._analyze_if_expr(expr)
        elif isinstance(expr, TpyNamedExpr):
            typ = self._analyze_named_expr(expr)
        elif isinstance(expr, TpyAwait):
            typ = self._analyze_await(expr)
            # The operand above was analyzed pre-suspension; whatever the
            # enclosing statement does with the result runs post-resume,
            # when the caller may have mutated shared storage.
            self.narrowing.invalidate_suspension_facts()
        elif isinstance(expr, TpyLambda):
            typ = self._analyze_lambda(expr)
        elif isinstance(expr, TpyTruthResult):
            typ = self.truth.analyze_result(expr)
        elif isinstance(expr, TpyUnionTruth):
            typ = self.truth.analyze_union(expr)
        elif isinstance(expr, TpyTruthRaise):
            if expr.evaluated is not None:
                self.analyze_expr(expr.evaluated)
            typ = self.analyze_expr(expr.raise_call)
        elif isinstance(expr, TpyCoerce):
            # Coercions are attached post-analysis; treat as the expected type.
            typ = expr.expected_type
        elif isinstance(expr, TpyStarUnpack):
            # `*xs` is only meaningful at a variadic-accepting call position,
            # where the handler routes it through `analyze_call_arg` (element
            # extraction) instead of here. Reaching the structural analyzer
            # means the surrounding call target does not accept *args -- reject
            # cleanly rather than falling through to the "Unknown expression
            # type" catch-all (or silently mis-typing the unpack as one arg).
            raise self.ctx.error(
                "Cannot use *unpacking here: the call target does not accept "
                "*args (only a variadic parameter can receive `*iterable`)",
                expr)
        else:
            raise self.ctx.error(f"Unknown expression type: {type(expr).__name__}", expr)

        self.ctx.set_expr_type(expr, typ)
        return typ

    def _call_result(self, expr: TpyCall, typ: TpyType) -> TpyType:
        """The type of call `expr`, whose callee returned `typ`, with what
        its result records: the borrow it lends, the copies it makes, the
        facts it invalidates."""
        typ = self._concrete_generator_call(expr, typ)
        if self.calls.stamp_result_borrow(expr, typ):
            # What lends the result is read-only, so the result is too.
            typ = _readonly_result(typ)
        if self.ctx.slot_step_commits():
            self._warn_frame_held_copies(expr)
            self.calls.defer_argument_copies(expr)
        record_protocol_arg_calls(self.ctx, expr)
        self.narrowing.invalidate_for_code_run(expr)
        return typ

    def _settle_unreceived_args(self, call: 'TpyCall | TpyMethodCall') -> None:
        """A probed argument no winner's parameter received (a call sema
        handles itself) takes the credit a non-readonly consumer gives."""
        for arg in (*call.args, *(call.kwargs or {}).values()):
            self.ctx.settle_operand(arg, False)

    def _method_call_result(self, expr: TpyMethodCall,
                            typ: TpyType) -> TpyType:
        """`_call_result` for method call `expr`."""
        typ = self._concrete_generator_call(expr, typ)
        if self.calls.stamp_result_borrow(expr, typ):
            typ = _readonly_result(typ)
        if self.ctx.slot_step_commits():
            self._warn_narrowed_lookup_arg(expr)
            self._warn_frame_held_copies(expr)
            self.calls.defer_argument_copies(expr)
            self.calls.defer_copy_receiver_call(expr)
        record_protocol_arg_calls(self.ctx, expr)
        self.narrowing.invalidate_for_code_run(expr)
        return typ

    def _complete_call(self, expr: TpyExpr, route: StepRoute | None,
                       slot: SlotHint | None,
                       hinted: bool) -> TpyType | None:
        """The slot step of a call whose callee's type parameters were
        inferred, by the route its record holds: the callee -- chosen once,
        the selection is its body -- is inferred again from its arguments'
        records and the slot, and receives them at the parameters that
        gives. A generic function call takes its winner again
        (`GenericCallRoute`), a generic record construction the one
        completion a pending instance's late resolution takes too
        (`GenericCtorRoute`, `CallAnalyzer.infer_generic_construction`), a
        generic method call the method its receiver resolved to
        (`GenericMethodRoute`). None when there is no such route, or the
        method call's receiver, met through its record, completed to
        another type: the call is analyzed again."""
        if isinstance(route, GenericMethodRoute):
            recv_rec = self.ctx.analysis_records.get(expr.obj)
            if recv_rec is None or self.analyze_expr(expr.obj) != recv_rec.typ:
                return None
        elif not isinstance(route, (GenericCallRoute, GenericCtorRoute)):
            return None
        scope = (self.ctx.slot_hint_scope(slot.map(unwrap_ref_type))
                 if hinted and slot is not None else nullcontext())
        expr.result_form = ResultForm.NOT_DECLARED
        with scope:
            if isinstance(route, GenericMethodRoute):
                typ = self._method_call_result(
                    expr, self.methods.complete_generic_method_call(
                        expr, route))
            elif isinstance(route, GenericCtorRoute):
                # The type its earlier step stamped would read as written
                # type arguments.
                expr.call_type = None
                typ = self._call_result(
                    expr, self.calls.infer_generic_construction(
                        expr, route.record_info))
            elif route.builtin:
                typ = self._call_result(
                    expr, self.calls._analyze_builtin_function_overloads(
                        expr, [expr.resolved_function_info.root]))
            else:
                typ = self._call_result(
                    expr, self.calls._analyze_single_function_call(
                        expr, expr.resolved_function_info.root))
        self.ctx.set_expr_type(expr, typ)
        return typ

    def analyze_condition(self, expr: TpyExpr, *,
                          selected_by: TpyExpr | None = None,
                          commit: bool = True) -> TpyType:
        """Analyze a truth-test position: an `if` / `while` / `assert` head,
        a comprehension filter, a ternary test, a `not` operand, the argument
        of a constructor that only tests it (`bool(...)`).

        The test jumps on each operand an `and` / `or` / ternary / `not`
        distributes it over, testing each reached operand once, wherever
        the test sits. CPython tests the operand an and/or yields again
        under `bool(...)` or a used `not`; TPy does not (documented in
        LANGUAGE_FEATURES). `selected_by`: the node whose value is the test
        (`bool(x)`, a used `not`), which takes the test of an operand that
        is a plain value, as the node testing it. A `not` under a test
        (`commit` off) leaves its leaves to that test."""
        self.mark_truth_test(expr)
        saved = self.ctx.truth_ok_node
        saved_leaves = self.ctx.truth_leaves
        # A plain value under `bool(...)` / a used `not` is that node's
        # operand, a value as written there.
        plain = selected_by is not None and not is_truth_select(expr)
        if plain:
            self.ctx.truth_leaves = ()
            # A `not` operand is still a test of that value, so a decided
            # one folds (`_fold_decided`); `bool(...)`'s argument is a value
            # passed, and a `not` operand is a bool value of its own.
            self.ctx.truth_ok_node = (
                (expr,) if isinstance(selected_by, TpyUnaryOp)
                and not (isinstance(expr, TpyUnaryOp) and expr.op == "!")
                else ())
        else:
            if commit:
                self.ctx.truth_leaves = tuple(truthy_operands(expr))
            # The operands an `and` / `or` / ternary / `not` distributes
            # the test over are tested for truth too, each once.
            self.ctx.truth_ok_node = (expr, *_jump_nodes(expr),
                                      *truthy_operands(expr))
        try:
            typ = self.analyze_expr(expr)
            if not plain and commit:
                record_test(self.ctx, expr)
        finally:
            self.ctx.truth_ok_node = saved
            self.ctx.truth_leaves = saved_leaves
        leaves = truthy_operands(expr)
        check_erased_truth_leaves(self.ctx, leaves)
        if plain:
            assert selected_by is not None
            self.truth.commit(selected_by, expr, self.ctx.get_expr_type(expr))
        elif commit:
            for leaf in leaves:
                self.truth.commit(leaf, leaf, self.ctx.get_expr_type(leaf))
        live = self.live_part(expr)
        if selected_by is not None and not plain and not is_truth_select(live):
            # A folded select (`True and x`) leaves its live operand, which
            # its consumer tests.
            own = live.truth_test
            if own is not None and own.operand is live:
                live.truth_test = None
            else:
                own = None
            selected_by.truth_test = own
        self._mark_tested_arms(expr)
        return typ

    def _mark_tested_arms(self, e: TpyExpr) -> None:
        """A ternary the test distributes over whose arm took a truth test
        of its own is tested arm by arm (`SelectUse.TESTED`): its arms need
        no one value type."""
        if isinstance(e, TpyUnaryOp) and e.op == "!":
            self._mark_tested_arms(e.operand)
        elif isinstance(e, TpyBinOp) and e.op in ("&&", "||"):
            self._mark_tested_arms(e.left)
            self._mark_tested_arms(e.right)
        elif isinstance(e, TpyIfExpr):
            if any(leaf.truth_test is not None
                   for arm in (e.then_expr, e.else_expr)
                   for leaf in truthy_operands(arm)):
                e.select_use = SelectUse.TESTED
            self._mark_tested_arms(e.then_expr)
            self._mark_tested_arms(e.else_expr)

    def analyze_branch(self, cond: TpyExpr) -> Branch:
        """Analyze truth-tested `cond`: its two paths (`branch_states`); the
        analysis goes on from their merge."""
        self.analyze_condition(cond)
        return self.branch_states(cond)

    def decide(self, e: TpyExpr) -> bool | None:
        """The value analyzed test `e` always has (`dead_arms`)."""
        return decided_truth(self.narrowing, e)

    def fold(self, e: TpyExpr) -> bool | None:
        """The bool literal analyzed test `e` folds to, None when it is
        undecided or runs code (`dead_arms.folded_truth`)."""
        return folded_truth(self.narrowing, e)

    def holder(self, node: TpyExpr) -> object | None:
        """The expression or statement that holds `node`, under analysis
        now: what takes its live part once it is decided. None when there
        is none to rewrite (an expression no statement holds)."""
        stack = self._expr_stack
        for i in range(len(stack) - 1, -1, -1):
            if stack[i] is node:
                return (stack[i - 1] if i
                        else self.ctx.func.borrow_tracker.current_stmt)
        return None

    def queue_live_part(self, holder: object, node: TpyExpr,
                        live: TpyExpr) -> None:
        """`node` is decided: `holder` takes `live` in its place, at once
        (`_place_live_part`); a value sink receiving `node` in a slot list of
        its own re-reads it (`live_part`). A trial analysis rewrites
        nothing."""
        if not self.ctx.trial_depth:
            self.ctx.func.decided_rewrites[node] = (holder, live)

    def live_part(self, node: TpyExpr) -> TpyExpr:
        """What `node` stands for in its slot: the live part a decided
        ternary / `and` / `or` / bool test queued (`queue_live_part`),
        followed through a live part decided in turn; any other node
        itself. A value sink's receive re-reads its slot through this,
        since a slot list it holds apart from the tree is no holder."""
        rewrites = self.ctx.func.decided_rewrites
        while True:
            entry = rewrites.get(node)
            if entry is None:
                return node
            node = entry[1]

    def _place_live_part(self, node: TpyExpr) -> None:
        """A node decided just now gives its holder its live part at once,
        before the holder reads its slot back (and decides how it stores
        what the slot holds). A slot step that does not commit (an overload
        probe) leaves the tree to the step that does (`reenter`)."""
        if not self.ctx.slot_step_commits():
            return
        self._fold_decided(node)
        entry = self.ctx.func.decided_rewrites.get(node)
        if entry is not None:
            holder, live = entry
            # A live part decided in its own analysis already gave its
            # slot to its own live part.
            live = self.live_part(live)
            # The holder's direct slots first: searching its whole subtree
            # per placement is quadratic in a wide holder
            # (BUGS.md#decided-expr-placement-quadratic).
            if (not replace_direct_child(holder, node, live)
                    and not replace_child(holder, node, live)):
                raise AssertionError(
                    f"Internal error: decided {type(node).__name__} at "
                    f"line {node.loc.line if node.loc else '?'} has no "
                    f"slot in its holder {type(holder).__name__}")

    def _fold_decided(self, node: TpyExpr) -> None:
        """A decided bool test whose evaluated part only reads is its bool
        literal (`dead_arms.folded_truth`): at a test position, over the
        Literal types and bound-once locals; at a value position (`b = mode
        == "rb"`), over the Literal types only -- a bound-once local stays a
        value as written there. A test that narrows a name past a Literal
        stays: the lowering binds the narrowed name from it."""
        roots = self.ctx.truth_ok_node[:1]
        test = any(n is node for r in roots
                   for n in (r, *truthy_operands(r, arms=False)))
        if (self.ctx.trial_depth
                or not isinstance(node, (TpyBinOp, TpyChainedCompare,
                                         TpyUnaryOp, TpyName, TpyCall))
                or isinstance(node, TpyUnaryOp) and node.op != "!"
                or isinstance(node, TpyName) and not test
                or node in self.ctx.func.decided_rewrites):
            return
        t = self.ctx.get_expr_type(node)
        holder = self.holder(node)
        if t is None or not is_bool_type(unwrap_qualifiers(t)) and (
                not test or isinstance(holder, TpyIfExpr)):
            # A ternary's arm in a test is still a value of its type.
            return
        taken = (folded_truth(self.narrowing, node, constants=test)
                 if holder is not None else None)
        if taken is None or test and _narrows(self._peek_branch(node), taken):
            return
        lit = TpyBoolLiteral(value=taken, loc=node.loc)
        self.ctx.set_expr_type(lit, BOOL)
        self.queue_live_part(holder, node, lit)

    def branch_states(self, e: TpyExpr) -> Branch:
        """The TRUE and FALSE paths out of `e`, analyzed just now; the path a
        decided test never takes is impossible. An `and` / `or` / `not` /
        ternary / chained comparison splits into its operands in the order
        they ran (`_record_branches`): each operand's facts hold for the
        operands after it, so a later operand's writes kill them on the
        ordinary path. Any other test proves what its syntax says
        (`NarrowingTracker.leaf_facts`)."""
        branch = self._branch_states(e)
        taken = self.decide(e)
        if taken is True:
            return branch._replace(on_false=dc_replace(
                branch.on_false, init_terminated=True))
        if taken is False:
            return branch._replace(on_true=dc_replace(
                branch.on_true, init_terminated=True))
        return branch

    def _branch_states(self, e: TpyExpr) -> Branch:
        rec = self._branches.pop(e, None)
        if rec is not None and rec[0] is self.ctx.func:
            return rec[1]
        return self._leaf_branch(e)

    def _peek_branch(self, e: TpyExpr) -> Branch:
        """`e`'s two paths, left for the `branch_states` that asks next."""
        rec = self._branches.get(e)
        if rec is not None and rec[0] is self.ctx.func:
            return rec[1]
        return self._leaf_branch(e)

    def _leaf_branch(self, e: TpyExpr) -> Branch:
        holds, fails = self.narrowing.leaf_facts(e)
        here = self.init.save()
        true_keys = holds.keys()
        false_keys = fails.keys()
        if not (true_keys or false_keys):
            return Branch(here, here)
        self.init.apply_guard(holds)
        on_true = self.init.save()
        self.init.restore(here)
        self.init.apply_guard(fails)
        on_false = self.init.save()
        self.init.restore(here)
        return Branch(on_true, on_false, true_keys, false_keys,
                      holds.members | fails.members)

    def _record_branches(self, e: TpyExpr, branch: Branch) -> None:
        """Leave `e`'s analysis at the merge of its two paths, and keep them
        for the `branch_states` that asks next."""
        self.init.restore(FlowFacts.merge(branch.on_true, branch.on_false))
        self._branches[e] = (self.ctx.func, branch)

    @contextmanager
    def _runs_conditionally(self) -> Iterator[None]:
        """Analyze an operand that may not run: its temporaries are built
        where it runs (`cond_operand_depth`)."""
        self.ctx.cond_operand_depth += 1
        try:
            yield
        finally:
            self.ctx.cond_operand_depth -= 1

    def mark_truth_test(self, expr: TpyExpr) -> None:
        """Record that `expr` is only tested for truth. The `and` / `or` /
        ternary nodes the test distributes over are themselves truth tests,
        so their operands need no one value type. Must precede the first
        analysis of `expr`, which caches its type."""
        selects: list[TpyExpr] = []
        truthy_operands(expr, selects)
        for node in selects:
            if node.select_use is None:
                node.select_use = SelectUse.TRUTH

    def analyze_expr_with_hint(self, expr: TpyExpr,
                               hint: SlotHint | TpyType | None) -> TpyType:
        """Analyze an expression with an optional type hint for inference.

        The type hint allows constructs like list() to infer their type parameters
        from context (e.g., function parameter type). A bare type is a DECLARED
        hint; a `SlotHint` also says which positions an inferred local's type
        decides, where the hint types what the value leaves open but converts
        no int into a float. With no hint the enclosing one stays in force.
        """
        slot = SlotHint.of(hint)
        if slot is None:
            return self.analyze_expr(expr)
        return self._analyze_expr_under_hint(expr, slot)

    def _fill_types(self, expr: TpyExpr) -> bool:
        """The argument shapes a fill-only hint (`SlotHint.fill`) types as
        a whole; a generic call's or a record construction's type
        parameters are filled by their inference. A lambda is not one:
        typed from one candidate before the winner is chosen, it would keep
        that typing if another won (the reason `_probe_arg_hint` drops a
        Callable hint), so it gets no fill, as a declared local's probe
        gives it no hint."""
        return (isinstance(expr, (*CONTAINER_KINDS, TpyTupleLiteral))
                or generic_constructor_factory(self.ctx, expr) is not None)

    def _forward_fill(self, select: TpyExpr, operand: TpyExpr,
                      ) -> AbstractContextManager[None]:
        """A ternary's or an and/or's value is one of its operands, so a
        fill-only hint for the select is one for each operand."""
        own = self.ctx.slot_hint_at(select)
        if own is None or not own.is_fill:
            return nullcontext()
        return self.ctx.slot_hint_scope(own.retarget(operand))

    def _hint_converts_int(self, value: TpyType,
                           hint: SlotHint | None) -> bool:
        """Whether binding `value` at `hint` would turn an int in it into a
        float at a position an inferred local decides: there the int stays
        an int, for the join the value meets next to refuse. Every site
        that would convert under a hint asks here."""
        view = hint.inferred_view() if hint is not None else None
        return view is not None and self._view_converts(view, value)

    def _view_converts(self, view: TpyType, value: TpyType) -> bool:
        if self.compat.deduction.int_float_mix(view, value) is not None:
            return True
        # A callable's return is the value it hands on: a lambda returning
        # an int at an inferred float return keeps its int return.
        view, value = peel_value(view)[0], peel_value(value)[0]
        return (isinstance(view, CallableType)
                and isinstance(value, CallableType)
                and self._view_converts(view.return_type, value.return_type))

    def _converting_element(self, types: Iterable[TpyType],
                            hint: SlotHint | None) -> TpyType | None:
        """The first of a literal's or comprehension's element types the
        hint would convert (`_hint_converts_int`): the container then keeps
        its own element types, for the join it meets next to refuse."""
        return next((t for t in types if self._hint_converts_int(t, hint)),
                    None)

    def _hint_gave_float(self, mix: InferredJoin, peers: Sequence[TpyExpr],
                         hint: SlotHint | None) -> bool:
        """Whether a hinted literal's peers mix an int only with a float the
        hint gave an element the source left empty (`[[], [2]]` over a
        `list[list[float]]` local). The source then mixes nothing: the
        literal keeps its int side, and the join with the hint's source --
        the rebound local's own type -- refuses it, naming the local."""
        return hint is not None and float_left_open(
            mix, peers, lambda e: generic_constructor_factory(self.ctx, e) is not None)

    def _mark_list_annotated(self, typ: TpyType, list_hint: SlotHint,
                             coerced_elem: TpyType | None) -> None:
        """Record the list type a pending list literal or comprehension was
        analyzed against as its annotation, which its deferred resolution
        then follows -- unless that would turn the ints it holds into the
        hint's floats (`_hint_converts_int`)."""
        if (not isinstance(typ, PendingListType)
                or list_hint.type is None
                or self._hint_converts_int(typ, list_hint)):
            return
        info = self.ctx.list_literal(typ.literal_id)
        if info is None:
            return
        info.has_explicit_annotation = True
        info.explicit_type = list_hint.type
        if coerced_elem is not None and info.coerced_element_type is None:
            info.coerced_element_type = coerced_elem

    @staticmethod
    def _bare_hint(hint: SlotHint) -> SlotHint:
        """`hint` without its readonly / Own wrappers."""
        return hint.map(lambda t: unwrap_own(unwrap_readonly(t)), peel=True)

    def _analyze_expr_under_hint(self, expr: TpyExpr, slot: SlotHint,
                                 coercion_ctx: CoercionContext | None = None,
                                 ) -> TpyType:
        """`coercion_ctx` is the context the caller coerces the value to
        the declared slot under (`analyze_at_slot`); None when the hint
        only types the value."""
        rec = self.ctx.analysis_records.get(expr)
        if rec is not None:
            typ = self.reenter(expr, slot, coercion_ctx, rec, hinted=True)
        else:
            self._expr_stack.append(expr)
            try:
                with self._route_frame(expr) as frame:
                    typ = self._analyze_expr_under_hint_raw(expr, slot,
                                                            coercion_ctx)
                self.note_analysis(expr, typ, slot, frame.route)
                self._place_live_part(expr)
            finally:
                self._expr_stack.pop()
        return self._pending_gate(
            expr, typ, slot if coercion_ctx is not None else None)

    def _analyze_expr_under_hint_raw(self, expr: TpyExpr, slot: SlotHint,
                                     coercion_ctx: CoercionContext | None,
                                     ) -> TpyType:
        slot = slot.map(unwrap_ref_type, peel=True)
        typ = self._analyze_hinted_shape(expr, slot, coercion_ctx)
        if typ is not None:
            self.read_slot(expr)
            return typ
        if not slot.is_closed:
            # An open position types nothing: only the shapes that hand its
            # closed parts on (`_analyze_hinted_shape`) read it.
            return self._first_analysis(expr, None)
        # Fall back to regular analysis, propagating hint through context
        # for functions that need it (e.g. unsafe_cast). The caller's gate
        # is the node's one gate: it knows the slot.
        with self.ctx.slot_hint_scope(slot):
            return self._first_analysis(expr, self.ctx.slot_hint_at(expr))

    def _analyze_hinted_shape(self, expr: TpyExpr, slot: SlotHint,
                              coercion_ctx: CoercionContext | None,
                              ) -> TpyType | None:
        """The type of `expr` when it is a shape typed from `slot` (a
        lambda, a function reference or a class at a callable slot, a
        select, a container literal or comprehension, ...); None for any
        other expression, which regular analysis types. An open hint
        (`SlotHint.open`) types only its closed parts: the shapes read its
        structure (`shape`), a consumer of the whole type its `type`,
        which an open hint does not have."""
        type_hint = slot.type
        open_hint = type_hint is None

        # Lambda with Fn/Callable type hint: infer param types from the hint.
        lambda_slot = slot.map(callable_part, peel=True)
        lambda_hint = lambda_slot.shape if lambda_slot is not None else None
        if lambda_slot is not None and not lambda_slot.is_closed:
            # An open callable slot is fitted as a generic call's callable
            # phase fits it: the open params are the ones it infers.
            lambda_slot = lambda_slot.as_callable_fit(expr)
        if (is_callable_type(lambda_hint)
                and isinstance(expr, (TpyLambda, TpyName))
                and type_hint is not None and _sync_marked(type_hint)):
            self.ctx.pending_closure_sync_checks.append(expr)
        if isinstance(expr, TpyLambda) and is_callable_type(lambda_hint):
            expr.escapes_without_parameter = (
                coercion_ctx is not CoercionContext.ARG)
            open_result = _lambda_open_result(lambda_slot)
            if open_result is not None:
                typ = self._analyze_lambda_with_fn_hint(
                    expr, lambda_slot, open_result=open_result)
                self.ctx.set_expr_type(expr, typ)
                return typ

        # Named function reference with Fn/Callable hint: resolve as function value.
        if isinstance(expr, TpyName) and is_callable_type(lambda_hint):
            result = self._try_resolve_function_ref(
                expr, lambda_slot,
                at_parameter=coercion_ctx is CoercionContext.ARG)
            ref = expr.function_ref_info if result is not None else None
            if (isinstance(result, CallableType) and ref is not None
                    and self._hint_converts_int(
                        ref.return_type,
                        lambda_slot.map(callable_return))):
                # As for a lambda: an inferred hint's float return does not
                # convert the function's int result.
                own_return = unwrap_own(ref.return_type)
                result = (make_fn_type(result.param_types, own_return)
                          if result.is_template
                          else CallableType(result.param_types, own_return))
            if result is None:
                result = self._try_class_factory(expr, lambda_slot)
            if result is not None:
                self.ctx.set_expr_type(expr, result)
                return result
        # A class named through a dotted path (`m.Outer.Inner`) at a
        # Callable/Fn slot, as a bare class name above.
        if isinstance(expr, TpyFieldAccess) and is_callable_type(lambda_hint):
            result = self._try_class_factory(expr, lambda_slot)
            if result is not None:
                self.ctx.set_expr_type(expr, result)
                return result

        # An and/or at a declared slot: its operands are analysed against
        # the declared type first, as a ternary's arms are.
        if isinstance(expr, TpyBinOp) and expr.op in ("&&", "||"):
            typ = self._analyze_binop(expr, declared_slot=slot,
                                      coercion_ctx=coercion_ctx)
            self.ctx.set_expr_type(expr, typ)
            return typ

        # Ternary expression: propagate hint to both branches
        if isinstance(expr, TpyIfExpr):
            typ = self._analyze_if_expr(expr, type_hint=slot,
                                        coercion_ctx=coercion_ctx)
            self.ctx.set_expr_type(expr, typ)
            return typ

        # Tuple literal with TupleType hint: pass per-element hints
        tuple_slot = slot.map(unwrap_own)
        tuple_hint = tuple_slot.shape
        if isinstance(expr, TpyTupleLiteral) and isinstance(tuple_hint, TupleType):
            if len(expr.elements) == len(tuple_hint.element_types):
                hints = [tuple_slot.map(element(k))
                         for k in range(len(tuple_hint.element_types))]
                typ = self._analyze_tuple_literal(expr, element_hints=hints,
                                                  coercion_ctx=coercion_ctx)
                self.ctx.set_expr_type(expr, typ)
                return typ

        ctor_td = generic_constructor_factory(self.ctx, expr)
        is_generic_constructor = ctor_td is not None

        # Check for empty list literal []
        is_empty_literal = isinstance(expr, TpyArrayLiteral) and not expr.elements

        if (is_generic_constructor or is_empty_literal) and not open_hint:
            # Unwrap ReadonlyType/OwnType so hints like Own[list[T]] work
            inner_hint = unwrap_readonly(type_hint)
            if isinstance(inner_hint, OwnType):
                inner_hint = inner_hint.wrapped
            # Check if type_hint matches the constructor's generic type
            hint_matches = False
            # An empty `[]` can also target a recursive-union hint through its
            # list member (e.g. JsonValue's list[JsonValue]), not just a direct
            # list[T] hint.
            union_list_member = None
            if ctor_td is not None:
                hint_matches = inner_hint.qualified_name() == ctor_td.qname
            elif is_list(inner_hint):
                # Empty literal [] can match list[T] hint
                hint_matches = True
            elif inner_hint.needs_wrapper():
                union_list_member = _find_list_member(inner_hint)
                hint_matches = union_list_member is not None

            if hint_matches:
                list_hint = inner_hint if is_list(inner_hint) else union_list_member
                if list_hint is not None:
                    # list[T]: Use PendingListType for potential Array optimization
                    elem_type = list_hint.get_element_type()
                    # Set call_type so codegen generates explicit type (e.g., std::vector<int>())
                    if is_generic_constructor:
                        expr.call_type = inner_hint  # type: ignore
                    if self.ctx.func.current_function is None:
                        typ = make_list(elem_type)
                    else:
                        literal_id = self.literal_id_for(expr)
                        info = ListLiteralInfo(
                            literal_id=literal_id,
                            expr=expr,
                            element_type=elem_type,
                            size=0,
                            is_global=self.ctx.is_top_level,
                            has_explicit_annotation=True,
                            explicit_type=list_hint,
                        )
                        self.keep_literal(info)
                        typ = PendingListType(elem_type, 0, literal_id)
                    self.ctx.set_expr_type(expr, typ)
                    return typ
                else:
                    # Other generic types (Array, etc.): use hint directly
                    # Set call_type so codegen knows the concrete template type
                    if is_generic_constructor:
                        expr.call_type = inner_hint  # type: ignore
                    self.ctx.set_expr_type(expr, inner_hint)
                    return inner_hint

        # Non-empty array literal with list type hint
        # (e.g. return [x, y] with -> Own[list[T]], or x: list[int32|None] = [1, None])
        if isinstance(expr, TpyArrayLiteral) and expr.elements:
            inner = self._bare_hint(slot)
            inner_hint = inner.shape
            if is_array(inner_hint) or is_list(inner_hint):
                result = self._analyze_array_literal(
                    expr, inner.map(type_arg(0)))
                self._mark_list_annotated(result, inner,
                                          inner_hint.get_element_type())
                self.ctx.set_expr_type(expr, result)
                return result
            # Recursive union type with a list member: propagate the union
            # as element hint so nested list literals infer as list[Tree]
            # (e.g. x: Tree = [1, [3, 4]] where type Tree = int | list[Tree])
            if not open_hint and inner_hint.needs_wrapper():
                list_member = _find_list_member(inner_hint)
                if list_member is not None:
                    # The element is the list member's element, which is
                    # this union only for a self-recursive one.
                    resolve = self.ctx.registry.resolve_recursive_refs
                    result = self._analyze_array_literal(
                        expr, inner.map(_find_list_member).map(type_arg(0)).map(resolve))
                    self._mark_list_annotated(
                        result, inner.map(_find_list_member),
                        resolve(list_member.get_element_type()))
                    self.ctx.set_expr_type(expr, result)
                    return result

        # A list repetition with a list type hint: its elements meet the
        # hint's element as a literal's do.
        if isinstance(expr, TpyListRepeat):
            inner = self._bare_hint(slot)
            if is_list(inner.shape):
                typ = self._analyze_list_repeat(
                    expr, expected_elem=_expected_of(
                        inner.map(type_arg(0))))
                self.ctx.set_expr_type(expr, typ)
                return typ

        # List comprehension with list type hint: propagate element type
        if isinstance(expr, TpyListComprehension):
            inner = self._bare_hint(slot)
            if is_list(inner.shape) or is_array(inner.shape):
                typ = self._analyze_list_comprehension(
                    expr, expected_elem=inner.map(type_arg(0)))
                self._mark_list_annotated(typ, inner, None)
                self.ctx.set_expr_type(expr, typ)
                return typ

        # Dict comprehension with dict type hint: propagate key/value types
        if isinstance(expr, TpyDictComprehension):
            inner = self._bare_hint(slot)
            if is_dict(inner.shape):
                typ = self._analyze_dict_comprehension(
                    expr, key_hint=inner.map(type_arg(0)),
                    value_hint=inner.map(type_arg(1)))
                self.ctx.set_expr_type(expr, typ)
                return typ

        # Dict literal with dict type hint
        if isinstance(expr, TpyDictLiteral):
            inner = self._bare_hint(slot)
            if isinstance(inner.shape, OptionalType) and is_dict(inner.shape.inner):
                # A literal at an `Optional[dict]` slot is the dict member's:
                # the None alternative cannot be written as a literal, so the
                # member is the only annotation the key/value can take.
                inner = inner.map(optional_inner)
            inner_hint = inner.shape
            if is_dict(inner_hint):
                result = self._analyze_dict_literal(
                    expr, inner.map(type_arg(0)), inner.map(type_arg(1)))
                self.ctx.set_expr_type(expr, result)
                return result
            if not open_hint and inner_hint.needs_wrapper():
                dict_member = _find_dict_member(inner_hint)
                if dict_member is not None:
                    resolve = self.ctx.registry.resolve_recursive_refs
                    result = self._analyze_dict_literal(
                        expr, inner.map(_find_dict_member).map(type_arg(0)),
                        inner.map(_find_dict_member).map(type_arg(1)).map(resolve))
                    self.ctx.set_expr_type(expr, result)
                    return result

        # Set comprehension with set type hint: propagate element type
        if isinstance(expr, TpySetComprehension):
            inner = self._bare_hint(slot)
            if is_set(inner.shape):
                typ = self._analyze_set_comprehension(
                    expr, expected_elem=inner.map(type_arg(0)))
                self.ctx.set_expr_type(expr, typ)
                return typ

        # Non-empty set literal with set type hint
        if isinstance(expr, TpySetLiteral) and expr.elements:
            inner = self._bare_hint(slot)
            if is_set(inner.shape):
                result = self._analyze_set_literal(
                    expr, inner.map(type_arg(0)))
                self.ctx.set_expr_type(expr, result)
                return result

        return None

    def _int_type_param_read(self, expr: TpyName) -> TpyType:
        value_t = self.ctx.default_int_type
        conv = int_tparam_conversion(self.ctx, expr, value_t,
                                     CoercionContext.ARG,
                                     "constant generic read")
        assert conv is not None
        self.ctx.func.int_tparam_reads.append((expr, conv))
        return value_t

    def _analyze_name(self, expr: TpyName) -> TpyType:
        """Analyze a name reference."""
        typ = self._name_read_type(expr)
        # Once the read is resolved, or a pending loop variable promoted.
        self.ctx.record_read_binding(expr)
        self.compat.record_read_keeps(expr, typ)
        return typ

    def _name_read_type(self, expr: TpyName) -> TpyType:
        """The type of name read `expr`, diagnosing a read that no binding
        reaches."""
        comp = self.ctx.comp_binding(expr.name)
        if comp is not None:
            self.ctx.comp_var_reads[expr] = comp
        # A comprehension variable is not the consumed enclosing binding.
        else:
            self.ctx.check_read_not_consumed(expr)
        # Any read of a bound coroutine counts as (potential) consumption
        # for the never-consumed warning.
        self.ctx.func.unread_coro_locals.pop(expr.name, None)

        binding = self.ctx.resolve_name(expr.name, expr)
        # A generator its block kept closed with the block.
        closed = self.ctx.func.block_closed_frames.get(expr.name)
        if closed is not None:
            why, block = closed
            raise self.ctx.error(
                f"cannot use '{expr.name}' after the {block} it is bound in: "
                f"{why}, so '{expr.name}' is closed when the block ends; use "
                f"it inside the block only", expr)

        # No ephemeral-borrow closure-capture check is needed: an escaping closure
        # is Callable-typed and captures by value (copies the borrow's value -- safe),
        # while a by-reference Fn-typed closure is inline / non-escaping (used within
        # the iteration step). So no closure can retain an ephemeral frame-slot borrow
        # past its step.

        # A value read of an INT type param is a default-int value; the
        # body-end rewrite puts the conversion of the raw constant in the
        # name's place (`PendingNums.settle_all`).
        if comp is None and type_param_kind(binding) is TypeParamKind.INT:
            return self._int_type_param_read(expr)

        # Use namespace for unified lookup (includes builtins)
        if not self.ctx.func.current_ns:
            binding = None
        self.refuse_cls_value(expr, binding)
        typ = self.variable_type(expr, binding, read=True)
        self.ctx.note_final_read(expr, binding)
        if typ is None:
            return self._builtin_read_type(expr, binding)
        result = self.narrowing.narrow_name_type(expr.name, typ)
        return self._apply_own_wrapper(expr, result)

    def refuse_cls_value(self, expr: TpyName,
                         binding: 'NameBinding | None') -> None:
        """A classmethod's `cls` named as a value (read or written): it
        has no value form without `type[T]`."""
        if (binding is not None and expr.name == "cls"
                and binding.kind in (BindingKind.RECORD, BindingKind.ENUM)
                and self.ctx.func.current_function is not None
                and self.ctx.func.current_function.is_classmethod):
            raise self.ctx.error(
                "'cls' can only be used to construct ('cls(...)') or to "
                "access class members ('cls.NAME') -- passing or returning "
                "a class as a value needs 'type[T]', which is not supported yet",
                expr)

    def _builtin_read_type(self, expr: TpyName,
                           binding: 'NameBinding | None') -> TpyType:
        """The type of a read of a builtin (`len`, `__name__`)."""
        if binding is not None:
            return binding.type
        return self.ctx.builtin_names[expr.name]

    def variable_type(self, name: TpyName, binding: 'NameBinding | None', *,
                      read: bool) -> TpyType | None:
        """The type of variable `name`, read or rebound, given the binding
        `resolve_name` found for it: diagnoses a binding that is not a
        variable and a name nothing binds. None for a builtin, which only
        a `read` accepts."""
        if binding is not None:
            if binding.kind == BindingKind.VARIABLE:
                return binding.type
            if read and binding.kind == BindingKind.BUILTIN:
                return None
            # FUNCTION, RECORD, MODULE, IMPORTED_NAME: the name exists but
            # isn't usable as a variable.
            raise self.ctx.error(f"'{name.name}' is not a variable", name)
        # Migration bridge: scope may contain names not yet in namespace
        # (e.g., during incremental namespace adoption). Remove once all
        # name registration flows go through Namespace.
        scope = self.ctx.func.current_scope
        typ = scope.bound_type(name.name)
        if typ is None:
            if read and name.name in self.ctx.builtin_names:
                return None
            # Lazy promotion of loop-scoped variables referenced after the loop
            if not self._promote_pending_loop_var(name.name, name):
                raise self.ctx.error(outer_name_miss(name.name)
                                     or f"Undefined variable: '{name.name}'", name)
            typ = scope.bound_type(name.name)
        self.ctx.check_assigned(name.name, name)
        return typ

    def _apply_own_wrapper(self, expr: TpyName, result: TpyType) -> TpyType:
        """Derive OwnType wrapping at use time for local variable names.

        Params keep their FunctionInfo type (Ref/Own is a C++ contract).
        Owned locals (rvalue-init, not ref-returning) get OwnType at
        non-last-use, bare T at last-use (auto-move).
        """
        name = expr.name
        if not self.compat.gives_some(expr, t=result):
            # A holder of a readonly object never gives it away: every
            # read lends it, the last one included.
            return unwrap_own(result)
        # Params: FunctionInfo type already carries Ref/Own.
        # Reassigned params fall through to local derivation.
        if name in self.ctx.func.current_param_names:
            if name not in self.ctx.func.current_reassigned_vars:
                # Strip Own at last-use for auto-move (same as before)
                if (isinstance(result, OwnType)
                        and expr in self.ctx.all_last_uses
                        and not self.compat.demoted_by_hidden_borrow(expr)):
                    return result.wrapped
                return result
        # Locals: derive OwnType from owned_locals set.
        # Scope stores bare T; wrap when owned and not at last-use.
        if (not result.is_value_type()
                and not isinstance(result, (OwnType, RefType, NoneType,
                                            PendingListType, PendingDictType, PendingSetType,
                                            PendingViewType, PendingGenericInstanceType))
                and name in self.ctx.func.owned_locals
                and name not in self.ctx.func.hoisted_vars
                and name not in self.ctx.func.loop_vars):
            if (expr not in self.ctx.all_last_uses
                    or self.compat.demoted_by_hidden_borrow(expr)):
                return OwnType(result)
        return result

    def _pending_decl_anchor(self, bind_stack: tuple[TpyStmt, ...]) -> TpyStmt:
        """The statement a loop-body-first local pre-declares in front of.

        Python locals are function-scoped, so the one declaration has to
        stand in a C++ scope enclosing BOTH the loop that binds the name and
        this read. That is the first enclosing statement the two do not
        share: inside the shared part they are in one block already, and
        anchoring on the loop itself would put the declaration inside a
        block the read is not in -- or, for a sibling loop, leave the first
        loop free to declare the name a second time.
        """
        read_stack = self.ctx.func.compound_stack
        shared = 0
        while (shared < len(bind_stack) and shared < len(read_stack)
               and bind_stack[shared] is read_stack[shared]):
            shared += 1
        return bind_stack[shared] if shared < len(bind_stack) else bind_stack[-1]

    def _promote_pending_loop_var(self, name: str,
                                  node: 'TpyExpr | TpyStmt | None' = None
                                  ) -> bool:
        """Promote a pending loop-scoped variable if present.

        Returns True if the variable was promoted: added to scope and
        registered for codegen pre-declaration. Whether it counts as
        assigned is not this read's call -- the binding site recorded that
        (when the loop provably ran) and the branch merges in between have
        already taken it back if only some arms bound it.
        """
        pending = self.ctx.func.pending_loop_vars.get(name)
        if pending is None:
            return False
        if name in self.ctx.func.pass_scoped_frames:
            self._check_frame_outlives_loop(name, node)
        var_type, orig_stmt = pending.var_type, pending.head_stmt
        self.ctx.func.pass_scoped_frames.pop(name, None)
        decl_stmt = self._pending_decl_anchor(pending.first_stack)
        # A body-declared local stays in the table: the promotion defines
        # it in the scope only, and the table is what the frame-local hoist
        # and its resolution sinks read -- popped, a local read after a
        # loop that suspends would be a case-block local read from another
        # case. The loop VARIABLE pops: its frame placement is the
        # for-head's own (hoist_loop_var below), a field here would be a
        # dead second one.
        if orig_stmt is not None:
            del self.ctx.func.pending_loop_vars[name]
        self.ctx.func.current_scope.define(name, var_type)
        # The one declaration stands at the anchor, which encloses this scope,
        # so the name's storage is no longer the loop body's: an alias taken
        # here does not outlive what it binds, and the escape check must not
        # read the binding's original depth and say it does.
        self.ctx.declare_local(
            name, self.ctx.func.current_scope.depth,
            block_depth=next(i for i, s in enumerate(pending.first_stack)
                             if s is decl_stmt))
        # Bound by a loop body that provably ran: the name is assigned here,
        # in the spelling the rest of sema reads.
        if not pending.credit_counts_at(self.ctx.func.compound_stack):
            # The credit was an earlier head's loop-scoped variable's; the
            # name's later reads are of a different C++ variable.
            self.ctx.func.loop_bound_assigned.discard(name)
        elif name in self.ctx.func.loop_bound_assigned:
            self.ctx.func.definitely_assigned.add(name)
        # Register for codegen pre-declaration at the binding's anchor
        self.ctx.record_branch_decls(decl_stmt, {name: var_type})
        # A str/bytes view now declared outside the loop body stays a view
        # only over storage that outlives the body; a body local that is not
        # hoisted itself is out of scope here, so the rule owns over it.
        self.calls.deduction.own_hoisted_view(
            name, self.ctx.block_locals_of.get(decl_stmt, frozenset()))
        # Mark the original for-loop's var for hoisted codegen (hidden counter)
        if isinstance(orig_stmt, TpyForEach) and name == orig_stmt.var:
            orig_stmt.hoist_loop_var = True
        return True

    def frame_scope_why(self, name: str, block: str) -> str | None:
        """Why the frame of a plain function's generator or coroutine local
        `name` may not be declared in front of `block`, where it is first
        bound, or None. The declaration is older than any local and outlives
        the block's passes, so the frame may borrow only what outlives the
        body and what nothing rebinds: a parameter the body never rebinds,
        the receiver, a module global."""
        fact = self.ctx.func.frame_local_roots.get(name)
        if fact is None:
            return "what it borrows cannot be traced"
        for root in sorted(fact[0], key=lambda r: r or ""):
            if root is None:
                return "it borrows a temporary"
            if (root in self.ctx.func.current_reassigned_vars
                    or not self.compat._name_outlives_body(root)):
                return (f"it borrows '{root}', and a generator declared in "
                        f"front of {block} may borrow only parameters the "
                        f"function never rebinds, the receiver and module "
                        f"globals")
        return None

    def _check_frame_outlives_loop(self, name: str,
                                   node: 'TpyExpr | TpyStmt | None') -> None:
        """A plain function's generator or coroutine bound in a loop body
        and read after the loop is declared in front of the loop, so every
        pass rebinds it there while the previous pass's frame is still
        open (`frame_scope_why`)."""
        src = self.ctx.func.frame_alias_sources.get(name)
        why = (f"it is another name for '{src}', which ends with the pass"
               if src is not None else self.frame_scope_why(name, "the loop"))
        if why is None:
            return
        raise self.ctx.error(
            f"cannot use '{name}' after the loop it is bound in: {why}; use "
            f"'{name}' inside the loop only",
            node if node is not None
            else self.ctx.func.frame_binding_nodes.get(name, [None])[0])

    def sync_pending_loop_var_type(self, name: str, var_type: TpyType) -> None:
        """Write a promoted loop-body local's JOINED type back to the pending
        table and to its pre-declaration.

        The table is the authority every later promotion reads -- the block
        that did the joining binding hands its scope back at its end -- so a
        binding that widened the local has to leave the widened type there,
        or the next block (or the read after it) would promote the stale
        first type and the one declaration would render two types.
        """
        pending = self.ctx.func.pending_loop_vars.get(name)
        if (pending is None or pending.head_stmt is not None
                or pending.var_type == var_type):
            return
        self.ctx.func.pending_loop_vars[name] = dc_replace(
            pending, var_type=var_type)
        self.ctx.record_branch_decls(self._pending_decl_anchor(pending.first_stack),
                                     {name: var_type})

    def _normalize_pending_container(self, t: TpyType) -> TpyType:
        """Normalize a pending container type to a concrete type with resolved IntLiteralType elements.

        Used in or/and/ternary type comparison: two PendingListType literals with the same
        element type but different IDs (or different IntLiteralType values) are compatible.
        """
        if isinstance(t, PendingListType):
            return resolve_int_literals(make_list(t.element_type), self.ctx.default_int_for_literal)
        if isinstance(t, PendingDictType):
            k = self.ctx.default_int_for_literal(t.key_type) if isinstance(t.key_type, IntLiteralType) else t.key_type
            k = FLOAT if isinstance(k, FloatLiteralType) else k
            v = self.ctx.default_int_for_literal(t.value_type) if isinstance(t.value_type, IntLiteralType) else t.value_type
            v = FLOAT if isinstance(v, FloatLiteralType) else v
            return make_dict(k, v)
        if isinstance(t, PendingSetType):
            elem = self.ctx.default_int_for_literal(t.element_type) if isinstance(t.element_type, IntLiteralType) else t.element_type
            elem = FLOAT if isinstance(elem, FloatLiteralType) else elem
            return make_set(elem)
        return t

    def _select_default_type(self, t: TpyType,
                             warn_node: TpyExpr | None = None) -> TpyType:
        """The type a select operand has when nothing on the other side
        resolves it: literals and pending containers at their defaults."""
        if isinstance(t, IntLiteralType):
            return self.ctx.default_int_for_literal(t, warn_node)
        if isinstance(t, FloatLiteralType):
            return FLOAT
        if isinstance(t, PendingViewType):
            return t.family.owned_type
        return self._normalize_pending_container(t)

    def _select_type_for_message(self, t: TpyType,
                                 python_literals: bool = False) -> str:
        if not (python_literals and isinstance(t, IntLiteralType)):
            t = self.compat.diag_type(self._select_default_type(t))
        t = resolve_int_literals(t, BIGINT if python_literals
                                 else self.ctx.default_int_for_literal)
        if isinstance(t, NominalType) and any(
                isinstance(a, UnknownElementType) for a in t.type_args):
            # An empty literal has no element type yet; `[]` is a `list`.
            return t.name
        return str(t)

    def _select_types_for_message(self, t: TpyType,
                                  e: TpyType) -> tuple[str, str]:
        ts = self._select_type_for_message(t)
        es = self._select_type_for_message(e)
        if ts == es:
            # Only a literal can make two unjoinable operands read alike at
            # their defaults (`(4, "d")` beside a `tuple[int32, str]`); name
            # it by its Python type, `int`.
            ts = self._select_type_for_message(t, python_literals=True)
            es = self._select_type_for_message(e, python_literals=True)
        return ts, es

    def _slot_converts(self, verdict: InferredJoin,
                       slot: SlotHint | None) -> bool:
        """Whether a declared float slot takes a select's int/float mix as
        its float: only a top-level operand pair, never one below a
        `T | None` (the value may be None) nor at a position an inferred
        local decides."""
        return (not verdict.nested and not verdict.through_optional
                and not self._hint_converts_int(verdict.int_side, slot))

    def _analyze_select_operand(self, e: TpyExpr, declared: SlotHint,
                                coercion_ctx: CoercionContext | None = None,
                                ) -> TpyType:
        """Analyze an operand of a select against the declared type of the
        select's slot, so a literal pins to it before the join sees the
        operands. A container literal takes the declared type while it is
        analysed; a tuple literal keeps its literal leaves, so they pin to
        the declared elements here. A variable keeps its own type: nothing
        converts it. `coercion_ctx` says the select's value is coerced to
        that slot, in that context: the operand is a value the slot
        receives, so a list literal it hands over undecided meets the
        slot's container here -- decided at the select's committed slot
        (`list_at_slot`)."""
        if coercion_ctx is not None:
            t = self.analyze_at_slot(e, declared, coercion_ctx)
            if self.pend.open_list(t):
                t = self.compat.list_at_slot(t, declared.type, e,
                                             coercion_ctx)
                self.ctx.set_expr_type(e, t)
        else:
            t = self.analyze_expr_with_hint(e, declared)
        slot = declared.map(
            lambda d: unwrap_readonly(unwrap_own(unwrap_ref_type(d))),
            peel=True)
        if (isinstance(e, TpyTupleLiteral) and isinstance(t, TupleType)
                and isinstance(slot.type, TupleType)
                and self.compat.is_type_compatible(t, slot.type)):
            t = self._resolve_literals_with_hint(t, slot)
            self.ctx.set_expr_type(e, t)
        return t

    def _select_join(self, t: TpyType, e: TpyType,
                     t_expr: TpyExpr, e_expr: TpyExpr,
                     slot: SlotHint | None = None) -> InferredJoin:
        """The one result type of a select -- `a if c else b`, `a or b`,
        `a and b` -- over operand types already stripped of Ref/Own. An
        inferred join, so an int meeting a float is refused (`type_join`).

        A literal or a pending container resolves against the OTHER operand,
        since the two must share one C++ type; readonly on either side stays
        on a reference result, which may alias that side. Two int literals
        meet a declared fixed-int `slot` at its type, as one literal would
        (each arm's conversion range-checks it); an overload probe, which
        has no slot yet, ranks the join as any other int-literal select
        (BUGS.md#select-int-literals-rank-as-default-int)."""
        if (isinstance(t, IntLiteralType) and isinstance(e, IntLiteralType)
                and t != e and t.value is not None and e.value is not None):
            slot_int = (unwrap_readonly(unwrap_own(slot.type))
                        if slot is not None and slot.is_declared else None)
            if slot_int is not None and is_fixed_int_type(slot_int):
                return InferredJoin(JoinOutcome.JOINED, slot_int)

        def join(t: TpyType, e: TpyType) -> TpyType | InferredJoin | None:
            if t == e:
                return t
            joined = self._select_join_bare(unwrap_readonly(t),
                                            unwrap_readonly(e), t_expr, e_expr)
            if isinstance(joined, InferredJoin):
                return joined
            if (joined is not None
                    and (isinstance(t, ReadonlyType)
                         or isinstance(e, ReadonlyType))):
                return make_readonly(joined)
            return joined
        return join_inferred_value_types(t, e, join)

    def _select_join_bare(self, t: TpyType, e: TpyType,
                          t_expr: TpyExpr,
                          e_expr: TpyExpr) -> TpyType | InferredJoin | None:
        if t == e:
            return t
        lt, le = self.pend.container_cells(t), self.pend.container_cells(e)
        if (lt is not None and le is not None
                and type(lt.tree) is type(le.tree)
                and not isinstance(lt.tree, PendingListType)):
            # Two dicts or sets whose cells decide: one C++ type, so each
            # arm is decided by what it holds and they must agree.
            if lt.cids == le.cids:
                return t
            for x, lc, node in ((t, lt, t_expr), (e, le, e_expr)):
                self.pend.force_list(node, x, lc,
                                     self.describe_pending_use(node))
            tc = self.pend.declared_form(self.pend.tree_type(lt))
            ec = self.pend.declared_form(self.pend.tree_type(le))
            return tc if tc == ec else None
        if isinstance(t, IntLiteralType) and isinstance(e, IntLiteralType):
            # Each literal at its own default, so `0 or 10**10` and
            # `10**10 or 0` both widen to the type that holds the big one.
            td = self.ctx.default_int_for_literal(t, t_expr)
            ed = self.ctx.default_int_for_literal(e, e_expr)
            return td if td == ed else widen_numeric_types(td, ed)
        if isinstance(t, IntLiteralType):
            if is_integer_type(e):
                return e
            t = self.ctx.default_int_for_literal(t, t_expr)
        if isinstance(e, IntLiteralType):
            if is_integer_type(t):
                return t
            e = self.ctx.default_int_for_literal(e, e_expr)
        if isinstance(t, FloatLiteralType) and isinstance(e, FloatLiteralType):
            return FLOAT
        if isinstance(t, FloatLiteralType):
            if is_float_type(e):
                return e
            t = FLOAT
        if isinstance(e, FloatLiteralType):
            if is_float_type(t):
                return t
            e = FLOAT
        # Both pending views of one family keep the pending type so view
        # deduction can chain the result back to the operands' resolution.
        if (isinstance(t, PendingViewType) and isinstance(e, PendingViewType)
                and t.family is e.family):
            return t
        if isinstance(t, PendingViewType):
            t = t.family.owned_type
        if isinstance(e, PendingViewType):
            e = e.family.owned_type
        if isinstance(t, PENDING_CONTAINER_TYPES) or isinstance(e, PENDING_CONTAINER_TYPES):
            return self._join_pending_containers(t, e)
        if t == e:
            return t
        return widen_numeric_types(t, e)

    def _join_pending_containers(
            self, t: TpyType, e: TpyType) -> TpyType | InferredJoin | None:
        """The select join of a pending container operand; an int/float mix
        between its elements and the other operand's comes back as that
        verdict, since the join's own pre-check does not descend a pending
        container beside a concrete one."""
        tn = self._normalize_pending_container(t)
        en = self._normalize_pending_container(e)
        if (isinstance(t, PENDING_CONTAINER_TYPES)
                and isinstance(e, PENDING_CONTAINER_TYPES)
                and self._unify_literal_types(t, e) is not None and tn == en):
            return tn
        for pending, target, swapped in ((t, en, False), (e, tn, True)):
            verdict = self._pin_select_pending(pending, target)
            if verdict.outcome is JoinOutcome.JOINED:
                return target
            if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
                return flipped(verdict) if swapped else verdict
        # A literal already pinned to its own declared type (`[2.5]` at a
        # `list[float]` slot) meets the other operand as that concrete type.
        return find_int_float_mix(tn, en)

    def _pin_select_pending(self, pending: TpyType,
                            target: TpyType) -> InferredJoin:
        """Resolve a pending container operand to the other operand's concrete
        container type, when it is that container spelled as a literal."""
        if (not isinstance(pending, PENDING_CONTAINER_TYPES)
                or isinstance(target, PENDING_CONTAINER_TYPES)
                or contains_pending_leaf(target)
                or any(isinstance(a, UnknownElementType)
                       for a in target.inner_types())
                or not self._pending_matches_hint(pending, target)):
            return InferredJoin(JoinOutcome.INCOMPATIBLE)
        deduction = self.calls.deduction
        if not self.compat.is_type_compatible(pending, target):
            # A float element beside an integer container is not assignable
            # at all, but it is the same int/float mix the pin names the
            # other way round.
            with self.ctx.probe_slot_scope(ProbeSlot.QUERY):
                verdict = deduction.pin_pending_container(pending, target)
            return (verdict if verdict.outcome is JoinOutcome.INT_FLOAT_MIX
                    else InferredJoin(JoinOutcome.INCOMPATIBLE))
        return deduction.pin_pending_container(pending, target)

    def _commit_select(self, expr: TpyExpr, result: TpyType,
                       operands: tuple[tuple[str, TpyType], ...],
                       context: str) -> None:
        """Make every operand of a select take the joined type, so the C++
        select has one operand type (e.g. None -> std::optional<T>).
        An and/or passes no operands: its value-select lowering casts mixed
        scalar operands itself, and a coercion would also reach an and/or
        that is only a condition."""
        if is_list(result):
            # A fixed-size literal operand would become an Array of its own
            # size; the operands must share the one `list` type.
            for pt in collect_pending_source_types(self.ctx, expr):
                if isinstance(pt, PendingListType):
                    info = self.ctx.list_literal(pt.literal_id)
                    if info is not None:
                        info.needs_list_type = True
        # At a slot that does not commit the join is decided only: the
        # operands keep their nodes (`coerce_expr`).
        for attr, operand_type in operands:
            if unwrap_readonly(operand_type) == unwrap_readonly(result):
                record_value(self.ctx, boundary_of(expr, attr),
                             getattr(expr, attr), result, row="L-equal",
                             kind=Kind.GAP, containers=False)
            # A readonly qualifier on the result only restricts the use.
            if unwrap_readonly(operand_type) != unwrap_readonly(result):
                setattr(expr, attr, self.compat.coerce_expr(
                    getattr(expr, attr), operand_type, result,
                    context, coercion_ctx=CoercionContext.INIT,
                    boundary=boundary_of(expr, attr)))

    def _logical_op_result_type(self, expr: TpyBinOp, left: TpyType,
                                right: TpyType,
                                declared_slot: SlotHint | None = None) -> TpyType:
        """Result type of `a and b` / `a or b`: the operand it yields, joined
        like a ternary's arms. Falls back to bool (the C++ &&/|| value) when
        the operands have no common type or either is a bool, which a truth
        test takes operand by operand; an int/float pair is refused unless
        the node is a truth test or a declared float slot converts it."""
        if is_bool_type(left) or is_bool_type(right):
            return BOOL
        lt = unwrap_own(unwrap_ref_type(left))
        rt = unwrap_own(unwrap_ref_type(right))
        if any(isinstance(unwrap_readonly(x), (NoneType, OptionalType, PtrType))
               or is_union_or_optional_type(unwrap_readonly(x))
               for x in (lt, rt)):
            # A nullable operand's select typing is not designed yet.
            return lt if lt == rt else BOOL
        verdict = self._select_join(lt, rt, expr.left, expr.right,
                                    declared_slot)
        result = verdict.joined
        if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
            slot_float = declared_float_slot(
                declared_slot.type if declared_slot else None)
            if (slot_float is not None and self._slot_converts(
                    verdict, declared_slot)):
                result = slot_float
            elif expr.select_use is None:
                op = "and" if expr.op == "&&" else "or"
                raise self.ctx.error(select_mix_message(
                    verdict, f"`{op}`", lambda ls, rs: f"{ls} {op} {rs}",
                    expr.left, expr.right, self._mix_operand_types(lt, rt),
                    expr is self.ctx.name_initializer), expr)
        if result is None:
            return BOOL
        # The operands are not coerced, but a literal must still fit the
        # joined type: `u or 300` over a uint8 would otherwise wrap.
        for attr, operand, operand_type in (("left", expr.left, lt),
                                            ("right", expr.right, rt)):
            if isinstance(operand_type, IntLiteralType):
                self.compat.check_type_compatible(
                    operand_type, result, "logical operand", operand.loc,
                    source_expr=operand, coercion_ctx=CoercionContext.INIT,
                    boundary=boundary_of(expr, attr))
            settle_record(self.ctx, boundary_of(expr, attr), operand, result,
                          row="L", kind=Kind.GAP)
        self._commit_select(expr, result, (), "logical operand")
        return result

    def _analyze_binop(self, expr: TpyBinOp,
                       declared_slot: SlotHint | None = None,
                       coercion_ctx: CoercionContext | None = None,
                       ) -> TpyType:
        """Analyze a binary operation. `declared_slot` is the declared type
        an and/or's value goes to; each operand is analysed against it, as
        a value that slot receives when the and/or is coerced to it (under
        `coercion_ctx`)."""
        with ExitStack() as operand_scope:
            if expr.op in ("in", "not in"):
                # The haystack is the receiver of `__contains__`, which
                # decides once resolved (`_analyze_binop_in`).
                operand_scope.enter_context(self.ctx.consuming(expr.right))
            result = self._analyze_binop_in(expr, declared_slot, coercion_ctx,
                                            operand_scope)
        record_operator(self.ctx, expr)
        return result

    def _dunder_operand_scope(
            self, expr: TpyBinOp, left_type: TpyType, stack: ExitStack,
    ) -> 'tuple[OpenCallArgs, list[FunctionInfo]] | None':
        """A right operand passed to the left operand's own operator dunder
        is that method's argument: when the left is a user record whose
        dunder the operator resolver tries first (`forward_dunders`, which
        are returned with the scope), the operand is scored against its
        overloads open and the winner decides it
        (`CallAnalyzer.open_call_args`). A comparison, a membership or
        identity test and `and` / `or` are answered before that resolver
        runs, so their operands are not handed over
        (BUGS.md#operator-dunder-container-operand)."""
        if (expr.op in _COMPARE_OPS
                or expr.op in ("&&", "||", "in", "not in", "is", "is not")):
            return None
        left = unwrap_qualifiers(left_type)
        if not (isinstance(left, NominalType) and left.is_user_record):
            return None
        overloads = self.operators.forward_dunders(left, expr.op)
        if not overloads:
            return None
        return stack.enter_context(self.calls.open_call_args(
            expr, [expr.right], overloads[0].name, scored=True)), overloads

    def _identity_pointees(self, expr: TpyBinOp, left_type: TpyType,
                           right_type: TpyType) -> tuple[TpyType, TpyType]:
        """The object types `a is b` compares the addresses of: both
        operands are objects (a record or reference container, a `Ptr` to
        one, or an Optional of one) of one class (`readonly` aside) or a
        subclass pair, or two containers of one kind whatever their element
        types -- `is` decides no types, and the runtime's `same_object`
        answers for two different C++ types. Every other operand pair is
        rejected here, so the lowering never re-derives admission."""
        prefix = "'is' / 'is not' can only compare"
        shown = (self.compat.call_type_text(left_type),
                 self.compat.call_type_text(right_type))
        pointees: list[TpyType] = []
        for t, spelled in ((left_type, shown[0]), (right_type, shown[1])):
            verdict = _identity_object(t, self._type_param_identity)
            if verdict == "value":
                raise self.ctx.error(
                    f"{prefix} objects: '{spelled}' is a value type and has "
                    f"no identity; use '=='", expr)
            self._reject_identity_gap(verdict, t, spelled, expr)
            if not isinstance(verdict, TpyType):
                raise self.ctx.error(
                    f"{prefix} objects or None, got {shown[0]} and "
                    f"{shown[1]}", expr)
            pointees.append(verdict)
        for operand, t in ((expr.left, left_type), (expr.right, right_type)):
            # A `Ptr` a call hands back points at an object that exists.
            if isinstance(repr_shape(t), PtrType):
                continue
            peeled = peel_value_wrappers(operand)
            if binds_owned_value(self.ctx, peeled):
                raise self.ctx.error(
                    f"{prefix} existing objects: a new object is never "
                    f"identical to another", expr)
            if origin_open(self.ctx, peeled):
                raise self.ctx.error(
                    f"{prefix} existing objects: "
                    f"{self._open_result_text(peeled)}", expr)
        lp, rp = pointees
        if without_readonly(lp) == without_readonly(rp):
            return lp, rp
        params = [p for p in (lp, rp)
                  if isinstance(repr_shape(p), TypeParamRef)]
        if params:
            lb, rb = repr_shape(lp), repr_shape(rp)
            if (self.compat.bound_reaches(lb, rb)
                    or self.compat.bound_reaches(rb, lb)):
                return lp, rp
            ls, rs = (self.compat.call_type_text(x) for x in (lb, rb))
            if len(params) == 2:
                raise self.ctx.error(
                    f"{prefix} objects of related types: '{ls}' and '{rs}' "
                    f"are separate type parameters (neither is bounded by "
                    f"the other)", expr)
            ps, cs = (ls, rs) if isinstance(lb, TypeParamRef) else (rs, ls)
            raise self.ctx.error(
                f"{prefix} objects of related types: '{ps}' is not bounded "
                f"by '{cs}' or a subclass of it", expr)
        ld, rd = self.compat.diag_type(lp), self.compat.diag_type(rp)
        if (isinstance(ld, NominalType) and isinstance(rd, NominalType)
                and not ld.is_user_record and not rd.is_user_record
                and ld.name == rd.name):
            # Two containers of one kind, element types aside (or a literal
            # whose elements are not decided yet).
            return lp, rp
        if (self.ctx.registry.is_subclass_of(lp, rp)
                or self.ctx.registry.is_subclass_of(rp, lp)):
            return lp, rp
        unrelated = (f"{prefix} objects of related types: "
                     f"'{self.compat.call_type_text(lp)}' and "
                     f"'{self.compat.call_type_text(rp)}' are unrelated "
                     f"(neither is a subclass of the other)")
        if not all(isinstance(repr_shape(t), (OptionalType, PtrType))
                   for t in (left_type, right_type)):
            raise self.ctx.error(unrelated, expr)
        names = (operand_spelling(expr.left) or "a",
                 operand_spelling(expr.right) or "b")
        raise self.ctx.error(
            f"{unrelated}; to test that both are None, write "
            f"'{names[0]} is None and {names[1]} is None'", expr)

    def _open_result_text(self, operand: TpyExpr) -> str:
        """Why an open `T` result operand is refused, named on the open
        result itself: the operand, or the call a member read reaches it
        through (`self.first().child`) -- binding that call's result to a
        name and reading the member off the name compiles, while binding
        the member read does not."""
        cur = operand
        while (isinstance(cur, (TpyFieldAccess, TpySubscript))
               and origin_open(self.ctx, cur.obj)):
            cur = cur.obj
        t = self.ctx.get_expr_type(cur)
        shape = _identity_shape(t) if t is not None else None
        name = (f"a result of type '{self.compat.call_type_text(shape)}'"
                if isinstance(shape, TypeParamRef) else "a generic result")
        if cur is operand:
            return (f"{name} may be a new object at some instantiations; "
                    f"bind it to a name first")
        return (f"the operand is read off {name}, which may be a new object "
                f"at some instantiations; bind that result to a name first, "
                f"then read the member off the name")

    def _bound_holder(self, ref: TypeParamRef) -> TypeParamRef:
        """The type parameter whose own bound ends `ref`'s `U: T` chain
        (`TypeOperations.bound_chain`): `ref` itself without a chain."""
        holder = ref
        for bound in self.type_ops.bound_chain(ref):
            if isinstance(bound, TypeParamRef):
                holder = bound
        return holder

    def _bound_excludes_none(self, ref: TypeParamRef) -> bool:
        """Whether no instantiation of `ref` is None: its chain ends at a
        class bound (`str`, `Node`), whose bound check refuses `X | None`,
        `None` and `Ptr[X]` type arguments. A protocol bound the NoneType
        fails still admits those (a `Ptr` satisfies `Deref`, an Optional
        `Default`), so none decides it -- `ReferenceType` included, which a
        sub-protocol lets a `Ptr` or an Optional meet
        (BUGS.md#reference-type-subprotocol-unsound)."""
        bound = self.type_ops.chain_bound(ref)
        return (isinstance(bound, NominalType)
                and not is_protocol_type(bound)
                and not self.protocols.satisfies_bound(NONE, bound))

    def _type_param_identity(self, ref: TypeParamRef) -> 'TpyType | str':
        """`_identity_object`'s verdict on type parameter `ref`: `ref` when
        its bound guarantees an object; "value" when every instantiation is
        a value type; "maybe-value" when the bound admits both; "generic"
        with no bound to read."""
        if self.type_ops.is_reference_type_param(ref):
            return ref
        bound = self.type_ops.chain_bound(ref)
        if bound is None:
            return "generic"
        if self.protocols.type_conforms_to_protocol(bound, VALUE_TYPE_PROTOCOL):
            return "value"
        return "maybe-value"

    def _reject_identity_gap(self, verdict: 'TpyType | str', t: TpyType,
                             spelled: str, expr: TpyBinOp) -> None:
        """The operand kinds `is` does not support yet, whatever the other
        operand is (`_identity_object`'s verdict)."""
        prefix = "'is' / 'is not' can only compare"
        shape = _identity_shape(t)
        if verdict in ("generic", "maybe-value") and isinstance(
                shape, TypeParamRef):
            name = self.compat.call_type_text(shape)
            holder = self._bound_holder(shape)
            hname = self.compat.call_type_text(holder)
            if verdict == "generic":
                why = ("has no bound, so it may be a value type"
                       if holder is shape else
                       f"is bounded by '{hname}', which has no bound, so it "
                       f"may be a value type")
                fix = "bound it" if holder is shape else f"bound '{hname}'"
                raise self.ctx.error(
                    f"{prefix} objects: '{name}' {why}, which has no "
                    f"identity; {fix} ('{hname}: ReferenceType')", expr)
            bound = self.type_ops.chain_bound(shape)
            assert bound is not None
            btext = f"'{self.compat.call_type_text(bound)}'"
            whose = (f"its bound {btext}" if holder is shape
                     else f"the bound of '{hname}', {btext},")
            raise self.ctx.error(
                f"{prefix} objects: '{name}' may be a value type, which has "
                f"no identity: {whose} admits value types; use a reference "
                f"bound instead "
                f"('{hname}: ReferenceType')", expr)
        if verdict == "union":
            # BUGS.md#identity-ref-union-rejects
            raise self.ctx.error(
                f"{prefix} objects of one class: a union operand "
                f"('{spelled}') is not supported yet", expr)
        if verdict == "protocol":
            # BUGS.md#identity-protocol-rejects
            raise self.ctx.error(
                f"{prefix} objects of one class: a protocol operand "
                f"('{spelled}') is not supported yet", expr)

    def _reject_never_none(self, operand: TpyExpr, t: TpyType,
                           expr: TpyBinOp) -> None:
        """`x is None` over an operand no None test admits: the gaps first;
        then, as a test, it is decided; any other use is rejected."""
        spelled = self.compat.call_type_text(t)
        verdict = _identity_object(t, self._type_param_identity)
        name = operand_spelling(operand)
        subject = f"'{name}'" if name is not None else "the operand"
        shape = _identity_shape(t)
        if isinstance(shape, TypeParamRef):
            # Only a class bound decides the test for every instantiation,
            # as at the concrete twin; a protocol bound admits None
            # (`T: ValueType`) or a nullable type argument, and a folded
            # test leaves nothing for the runtime to catch.
            if not self._bound_excludes_none(shape):
                raise self.ctx.error(
                    f"'is' / 'is not' can only compare objects or None: "
                    f"{subject} is a '{spelled}', which may be None at some "
                    f"instantiations and never at others; spell its type "
                    f"'{spelled} | None'", expr)
        else:
            self._reject_identity_gap(verdict, t, spelled, expr)
        if (any(n is expr for n in self.ctx.truth_ok_node)
                and self.fold(expr) is not None):
            # A test: its bool literal (`_fold_decided`), and the arm it
            # guards is dead. An operand that runs code would stay
            # evaluated beside the answer, which has no lowering.
            return
        raise self.ctx.error(
            f"{subject} is a '{spelled}', which is never None; "
            f"'is None' needs an Optional or Ptr operand", expr)

    def _analyze_binop_in(self, expr: TpyBinOp,
                          declared_slot: SlotHint | None,
                          coercion_ctx: CoercionContext | None,
                          operand_scope: ExitStack) -> TpyType:
        def operand(e: TpyExpr) -> TpyType:
            if declared_slot is not None and coercion_ctx is not None:
                return self._analyze_select_operand(e, declared_slot,
                                                    coercion_ctx)
            if declared_slot is not None:
                return self.analyze_expr_with_hint(e, declared_slot)
            if expr.op in ("&&", "||"):
                with self._forward_fill(expr, e):
                    return self.analyze_expr(e)
            if expr.op in _PENDING_NUM_BINOPS:
                with self.pend.sink(e):
                    return self.analyze_expr(e)
            if expr.op in ("is", "is not"):
                # Identity reads no elements, so an undecided container
                # operand keeps its element type open for its other uses.
                with self.pend.list_sink(e):
                    return self.analyze_expr(e)
            if expr.op in ("in", "not in") and e is expr.right:
                # A membership test compares the operand with a dict's keys,
                # a set's or a list's elements: one they hold leaves them
                # open, any other decides them first.
                with self.pend.list_sink(e):
                    t = self.analyze_expr(e)
                lc = self.pend.container_cells(t)
                if lc is None and value_leaves(t):
                    # A haystack holding a cell container's leaves without
                    # being one (`d.values()`) has no part to look up at:
                    # its `__contains__` resolves only at the decided type.
                    return self.pend.force_value(e, t)
                return self.decide_for_lookup(
                    e, t, self.membership_step(lc), left_type)
            return self.analyze_expr(e)
        left_type = operand(expr.left)
        dunder_scope = self._dunder_operand_scope(expr, left_type,
                                                  operand_scope)
        if expr.op in ("&&", "||"):
            check_erased_truth_leaves(self.ctx, truthy_operands(expr.left))
            if not any(n is expr for n in self.ctx.truth_ok_node):
                # A value select tests the left value it may select. Within
                # one source chain that value is the previous step's
                # selection, tested again
                # (BUGS.md#value-select-chain-retests-left).
                self.truth.commit(expr, expr.left,
                                  self.ctx.get_expr_type(expr.left))
            left = self.branch_states(expr.left)
            short = expr.op == "||"
            # Decided only when the left operand's test folds: one that
            # runs code leaves both operands live, as undecided.
            taken = self.fold(expr.left)
            holder = self.holder(expr) if taken is not None else None
            if holder is not None and taken is short:
                # The right operand never runs: the value is the left one.
                self._record_branches(expr, left)
                self.queue_live_part(holder, expr, expr.left)
                return left_type
            self.init.restore(left.on_true if expr.op == "&&"
                              else left.on_false)
            if holder is not None and not _narrows(left, not short):
                # The left operand always passes on: the value is the right.
                right_type = operand(expr.right)
                self._record_branches(expr, self.branch_states(expr.right))
                self.queue_live_part(holder, expr, expr.right)
                return right_type
            with self._runs_conditionally():
                right_type = operand(expr.right)
            right = self.branch_states(expr.right)
            if expr.op == "&&":
                self._record_branches(expr, left.then(right))
            else:
                self._record_branches(expr, left.orelse(right))
        else:
            right_type = operand(expr.right)
        if expr.op in RECORDED_OPS:
            self.ctx.register_operation(PendingOperation(expr, *(
                Operand(t, receiver_is_readonly(self.ctx, e, t),
                        t if isinstance(e, (TpyArrayLiteral, TpyDictLiteral,
                                            TpySetLiteral)) else None)
                for e, t in ((expr.left, left_type),
                             (expr.right, right_type)))))
        if expr.op in _PENDING_NUM_BINOPS and (
                is_pending_num(left_type) or is_pending_num(right_type)):
            deferred = self._pending_binop(expr, left_type, right_type)
            if isinstance(deferred, tuple):
                left_type, right_type = deferred
            elif deferred is not None:
                return deferred
            left_type = self.pend.current(left_type)
            right_type = self.pend.current(right_type)

        # Preserve declared Optional/Union type for identity checks when flow
        # narrowing resolved an expression to its inner type.
        if expr.op in ("is", "is not"):
            declared_left = self.narrowing.declared_type_for_expr(expr.left)
            if is_union_or_optional_type(declared_left):
                left_type = declared_left
            declared_right = self.narrowing.declared_type_for_expr(expr.right)
            if is_union_or_optional_type(declared_right):
                right_type = declared_right

        # Enforce Pythonic None identity checks for Optional values.
        # `x == None` / `x != None` on Optional values should use `is` / `is not`.
        if expr.op in ("==", "!="):
            left_is_none = isinstance(left_type, NoneType)
            right_is_none = isinstance(right_type, NoneType)
            if left_is_none or right_is_none:
                other = right_type if left_is_none else left_type
                if isinstance(other, OptionalType):
                    raise self.ctx.error(
                        "Use 'is None' / 'is not None' for Optional None checks "
                        "(not '==' / '!=')",
                        expr,
                    )
                if isinstance(other, PtrType):
                    raise self.ctx.error(
                        "Use 'is None' / 'is not None' for pointer None checks "
                        "(not '==' / '!=')",
                        expr,
                    )
                if isinstance(other, UnionType) and other.has_none_member():
                    raise self.ctx.error(
                        "Use 'is None' / 'is not None' for union None checks "
                        "(not '==' / '!=')",
                        expr,
                    )
                raise self.ctx.error(
                    f"Cannot compare {left_type} and {right_type} with '{op_spelling(expr.op)}'",
                    expr,
                )

        # Unwrap OwnType/RefType -- ownership/references don't affect operator resolution
        left_effective = unwrap_ref_type(left_type)
        left_effective = left_effective.wrapped if isinstance(left_effective, OwnType) else left_effective
        right_effective = unwrap_ref_type(right_type)
        right_effective = right_effective.wrapped if isinstance(right_effective, OwnType) else right_effective
        # Value optionals in operator expressions use runtime null checks unless
        # flow already proved non-None for the specific expression.
        expr.none_left = expr.none_right = None
        if expr.op not in ("is", "is not", "&&", "||", "in", "not in", "==", "!="):
            left_none = (isinstance(left_effective, OptionalType)
                         and left_effective.inner.is_value_type())
            right_none = (isinstance(right_effective, OptionalType)
                          and right_effective.inner.is_value_type())
            if left_none:
                left_effective = left_effective.inner
            if right_none:
                right_effective = right_effective.inner
            # The message names the other operand by its unwrapped type,
            # as the user wrote it (an int literal is `int`).
            if left_none:
                expr.none_left = NoneUse(
                    NoneUseKind.OPERAND, op=op_spelling(expr.op),
                    other=python_type_name(right_effective))
            if right_none:
                expr.none_right = NoneUse(
                    NoneUseKind.OPERAND, op=op_spelling(expr.op),
                    other=python_type_name(left_effective), none_left=False)
            if left_none or right_none:
                self.ctx.warning(OPTIONAL_NONE_ACCESS_WARNING, expr)

        # For ==/!=, unwrap Optional value-types only for operator resolution
        # (no warning -- C++ std::optional handles None comparison natively)
        if expr.op in ("==", "!="):
            if isinstance(left_effective, OptionalType) and left_effective.inner.is_value_type():
                left_effective = left_effective.inner
                expr.optional_safe_eq = True
            if isinstance(right_effective, OptionalType) and right_effective.inner.is_value_type():
                right_effective = right_effective.inner
                expr.optional_safe_eq = True

        # Helper to check if type is any numeric type
        def is_numeric_type(t: TpyType) -> bool:
            return is_any_int_type(t) or is_any_float_type(t)

        # Identity operators (is / is not): None tests, enum and bool literal
        # identity (lowered to ==), and object identity (`_identity_pointees`)
        if expr.op in ("is", "is not"):
            left_check = repr_shape(left_type)
            right_check = repr_shape(right_type)
            # Enum identity: lower to ==/!=
            if is_enum_type(left_check) and is_enum_type(right_check):
                if same_class(left_check, right_check):
                    expr.op = "==" if expr.op == "is" else "!="
                    return BOOL
                raise self.ctx.error(
                    "Cannot compare enum types '{}' and '{}'".format(
                        *self.ctx.type_pair(left_check, right_check)),
                    expr,
                )
            # Bool literal identity: lower to ==/!=
            if is_bool_type(left_check) and isinstance(expr.right, TpyBoolLiteral):
                expr.op = "==" if expr.op == "is" else "!="
                return BOOL
            if is_bool_type(right_check) and isinstance(expr.left, TpyBoolLiteral):
                expr.op = "==" if expr.op == "is" else "!="
                return BOOL
            if isinstance(right_check, NoneType) or isinstance(left_check,
                                                               NoneType):
                other, other_type = ((expr.left, left_type)
                                     if isinstance(right_check, NoneType)
                                     else (expr.right, right_type))
                if none_identity_of(other_type) is False:
                    self._reject_never_none(other, other_type, expr)
                return BOOL
            expr.identity_pointees = self._identity_pointees(
                expr, left_type, right_type)
            return BOOL

        # Enum operators: base Enum supports == and != only;
        # IntEnum also supports ordering, comparison with integers, and arithmetic.
        # Membership is the right operand's `__contains__`, resolved below.
        if ((is_enum_type(left_effective) or is_enum_type(right_effective))
                and expr.op not in ("in", "not in")):
            left_is_int_enum = is_int_enum_type(left_effective)
            right_is_int_enum = is_int_enum_type(right_effective)
            is_comparison = expr.op in ("==", "!=", "<", ">", "<=", ">=")

            if is_comparison:
                # IntEnum vs another number: coerce enum to underlying type.
                # A float or a bool under an Optional has no render beside an
                # enum narrowed from one
                # (BUGS.md#int-enum-inside-container-compare-refused).
                if (is_number_type(left_effective) and is_number_type(right_effective)
                        and not same_class(left_effective, right_effective)
                        and all(is_any_int_type(t) or is_int_enum_type(t)
                                or not isinstance(unwrap_qualifiers(raw),
                                                  OptionalType)
                                for t, raw in (
                                    (left_effective, left_type),
                                    (right_effective, right_type)))):
                    # Both of two enums convert to the type of this one.
                    both = comparison_type(left_effective, right_effective)
                    expr.int_enum_coercion = (
                        right_effective if not left_is_int_enum
                        or right_is_int_enum
                        and own_number_type(right_effective) == both
                        else left_effective)
                    return BOOL
                if is_enum_type(left_effective) and is_enum_type(right_effective):
                    if not same_class(left_effective, right_effective):
                        raise self.ctx.error(
                            "Cannot compare enum types '{}' and '{}'".format(
                                *self.ctx.type_pair(left_effective, right_effective)),
                            expr,
                        )
                    # IntEnum supports ordering; base Enum does not
                    if expr.op in ("<", ">", "<=", ">=") and not left_is_int_enum:
                        raise self.ctx.error(
                            f"Ordering operators not supported for enum type '{left_effective.name}'",
                            expr,
                        )
                    # IntEnum ordering needs cast to underlying type
                    if left_is_int_enum and expr.op in ("<", ">", "<=", ">="):
                        expr.int_enum_coercion = left_effective
                    return BOOL
                # One side is enum, other is not (and not int for IntEnum)
                enum_name = left_effective.name if is_enum_type(left_effective) else right_effective.name
                raise self.ctx.error(
                    f"Cannot compare '{enum_name}' with '{right_effective if is_enum_type(left_effective) else left_effective}'",
                    expr,
                )

            # Non-comparison ops: IntEnum arithmetic is handled below;
            # base Enum in arithmetic is an error
            if not left_is_int_enum and not right_is_int_enum:
                enum_name = left_effective.name if is_enum_type(left_effective) else right_effective.name
                raise self.ctx.error(
                    f"Operator '{op_spelling(expr.op)}' not supported for enum type '{enum_name}'",
                    expr,
                )

        # Tuple comparison: ==, !=, <, <=, >, >= with element-wise validation
        if isinstance(left_effective, TupleType) or isinstance(right_effective, TupleType):
            # Both shapes (membership in a tuple literal `x in (a, b, c)` and
            # tuple-as-key `key in dict`) are handled by the in/not-in section
            # below; fall through here.
            if expr.op in ("in", "not in"):
                pass
            elif expr.op in ("==", "!=", "<", "<=", ">", ">="):
                if not (isinstance(left_effective, TupleType) and isinstance(right_effective, TupleType)):
                    raise self.ctx.error(
                        f"Cannot compare {left_effective} with {right_effective}",
                        expr,
                    )
                if len(left_effective.element_types) != len(right_effective.element_types):
                    raise self.ctx.error(
                        f"Cannot compare tuples of different lengths: "
                        f"{self.compat.call_type_text(left_effective)} vs "
                        f"{self.compat.call_type_text(right_effective)}",
                        expr,
                    )
                for i, (lt, rt) in enumerate(zip(
                    left_effective.element_types, right_effective.element_types
                )):
                    if lt != rt and not are_numbers(lt, rt):
                        try:
                            self.compat.check_type_compatible(
                                lt, rt, "tuple comparison", source_expr=expr,
                                boundary=boundary_of(expr, "operands", i))
                        except SemanticError:
                            try:
                                self.compat.check_type_compatible(
                                    rt, lt, "tuple comparison",
                                    source_expr=expr,
                                    boundary=boundary_of(expr, "operands", i))
                            except SemanticError:
                                raise self.ctx.error(
                                    f"Cannot compare tuple element {i}: "
                                    f"{self.compat.call_type_text(lt)} vs "
                                    f"{self.compat.call_type_text(rt)}",
                                    expr,
                                )
                    # For ordering ops, validate that element types support the operator
                    if expr.op in ("<", "<=", ">", ">="):
                        # An Optional element has no ordering: CPython raises
                        # TypeError when a None meets `<`, and a null
                        # pointer-repr slot would be dereferenced by the C++
                        # lexicographic compare (tuple_lt's non-null contract).
                        if (isinstance(unwrap_readonly(lt), OptionalType)
                                or isinstance(unwrap_readonly(rt), OptionalType)):
                            opt_t = (lt if isinstance(unwrap_readonly(lt), OptionalType)
                                     else rt)
                            raise self.ctx.error(
                                f"Cannot order tuples on element {i} "
                                f"('{opt_t}'): ordering is undefined for an "
                                f"optional element (None does not support "
                                f"'{op_spelling(expr.op)}')",
                                expr,
                            )
                        self._validate_comparison(expr, lt, rt)
                return BOOL
            else:
                raise self.ctx.error(
                    f"Operator '{op_spelling(expr.op)}' is not supported for tuple types",
                    expr,
                )

        # Comparison operators return Bool
        if expr.op in ("==", "!=", "<", ">", "<=", ">="):
            # Validate that user record types support the comparison
            self._validate_comparison(expr, left_effective, right_effective)
            self._resolve_comparison(
                expr, left_effective, right_effective,
                None if (expr.none_left or expr.none_right) else (left_type, right_type))
            return BOOL

        # Membership operators (in, not in) return Bool
        if expr.op in ("in", "not in"):
            # A readonly haystack dispatches to the same `__contains__` as a
            # mutable one (the method-call receiver rule), which then must be
            # readonly itself.
            right_type = unwrap_send_sync(unwrap_ref_type(right_type))
            haystack_type = right_type
            right_type = unwrap_readonly(right_type)
            if isinstance(right_type, OwnType):
                right_type = right_type.wrapped
            # TypedDict: "key" in td -> compile-time field presence check
            right_record = self.ctx.registry.get_record_for_type(right_type)
            if right_record and right_record.is_typed_dict:
                if not isinstance(expr.left, TpyStrLiteral):
                    raise self.ctx.error(
                        f"TypedDict '{right_type.name}' membership test requires a string literal key",
                        expr.left)
                key = expr.left.value
                for fld in right_record.fields:
                    if fld.name == key:
                        expr.typed_dict_in_field = key
                        expr.typed_dict_in_always_true = not right_record.is_total_false
                        return BOOL
                raise self.ctx.error(
                    f"TypedDict '{right_type.name}' has no key '{key}'", expr.left)
            if right_record:
                contains_overloads = self.operators.dunder_overloads(
                    right_record, "__contains__", printed=True)
                if contains_overloads:
                    # A literal needle is ranked as the literal, as the
                    # explicit call's argument is.
                    check_left = left_type
                    leaf = self._contains_leaf(right_type, expr.left,
                                               left_type)
                    readonly_right = receiver_is_readonly(
                        self.ctx, expr.right, haystack_type)
                    pick = self.resolve_implicit_dunder(
                        contains_overloads, right_type,
                        [leaf if leaf is not None else check_left],
                        readonly_right, "__contains__", expr)
                    subst_overloads = pick.candidates
                    if pick.matched is not None:
                        matched = pick.matched
                        original_method = pick.original
                        type_subst = pick.type_subst
                        self.operators.check_class_bounds(
                            original_method, right_type, type_subst, expr)
                        # `x in h` is an `h.__contains__(x)` call on h.
                        credit_implicit_receiver_call(
                            self.ctx, expr.right, right_type, original_method,
                            "__contains__", expr)
                        haystack = self.ctx.handle_consumer(expr.right)
                        if haystack is not None:
                            haystack.settle(
                                not call_mutates_receiver(original_method))
                        expr.resolved_contains = original_method
                        passed = (self.pend.pass_at_leaf(
                            expr.left, left_type, leaf, "membership test")
                            if leaf is not None else expr.left)
                        if passed is not expr.left:
                            # Its conversion to the leaf is judged once
                            # the leaf settles.
                            expr.left = passed
                            return BOOL
                        lookup = unwrap_readonly(matched.params[0].type)
                        if is_pending_num(lookup):
                            # A key looked up in a dict whose cells decide
                            # its keys must fit them once they settle.
                            self.compat.check_type_compatible(
                                left_type, lookup, "membership test",
                                loc=expr.loc, source_expr=expr.left,
                                boundary=boundary_of(expr, "left"))
                            return BOOL
                        expr.contains_by_call = membership_is_call(matched)
                        needle_args = [expr.left]
                        if expr.contains_by_call:
                            # The test is the explicit `h.__contains__(x)`
                            # call, so the needle is received as its
                            # argument and C++ sees that conversion. A
                            # binding's own lookup compares the needle by
                            # value (an out-of-range `int` is simply
                            # absent), so it is not converted.
                            self.calls.receive_winner_args(
                                None, needle_args, [left_type],
                                matched.params[:1], original_method,
                                boundaries=[boundary_of(expr, "left")])
                            expr.left = needle_args[0]
                        else:
                            self._needle_landing(expr, left_type, right_type)
                        # Either way it is the `h.__contains__(x)` call:
                        # what the callee writes or keeps of its operands
                        # is that call's. A runtime symbol's lookup is not
                        # checked for borrowed-container arguments
                        # (TODO.md "one write record per executed call").
                        runtime = binds_runtime_symbol(original_method)
                        self.calls.commit_facts(
                            expr, matched,
                            CallOperands(matched, expr.right, needle_args),
                            borrow_check=not runtime)
                        expr.contains_call = TpyMethodCall(
                            obj=expr.right, method="__contains__",
                            args=[expr.left], resolved_function_info=matched,
                            const_receiver=pins_const_receiver(
                                matched, subst_overloads),
                            loc=expr.loc)
                        self.ctx.set_expr_type(expr.contains_call,
                                               matched.return_type)
                        # The synthesized call is the committed one: it
                        # reads the record the test committed.
                        writes = self.ctx.call_arg_writes.get(expr)
                        if writes is not None:
                            self.ctx.call_arg_writes[expr.contains_call] = writes
                        # The needle is converted as the synthesized call's
                        # argument.
                        move_holder(self.ctx, expr, ("left", None),
                                    expr.contains_call, ("param", 0))
                        if not runtime:
                            # It runs TPy code: the kills of the explicit
                            # call.
                            self.narrowing.invalidate_for_code_run(
                                expr.contains_call)
                        return BOOL
                    # No __contains__ overload matched. CPython calls
                    # `__contains__` whenever the class defines it, so
                    # iteration never answers instead: the membership is
                    # refused. The one variant a needle can reach states its
                    # own reason first (a missed bound, an int literal out of
                    # range).
                    int_overload = None
                    if isinstance(left_type, IntLiteralType):
                        for o in subst_overloads:
                            if (o.params and int_traits_of(
                                    o.params[0].type) is not None):
                                int_overload = o
                                break
                    taker = (int_overload if int_overload is not None
                             else subst_overloads[0]
                             if len(subst_overloads) == 1 else None)
                    def needle_slot(o: FunctionInfo) -> bool:
                        return (bool(o.params)
                                and not o.params[0].keyword_only
                                and not o.params[0].is_variadic
                                and not o.params[0].is_kwargs)

                    def takes_needle(o: FunctionInfo) -> bool:
                        return needle_slot(o) and all(
                            p.has_default or p.is_variadic or p.is_kwargs
                            for p in o.params[1:])
                    # A variant that cannot take the needle alone is
                    # named by its whole signature.
                    expected_str = " or ".join(
                        str(unwrap_ref_type(o.params[0].type))
                        if len(o.params) == 1 and needle_slot(o)
                        else self.compat.variant_text("__contains__", o)
                        for o in subst_overloads or contains_overloads
                        if o.params)
                    if (taker is not None and not taker.params
                            or not expected_str):
                        raise self.ctx.error(
                            f"Type mismatch in membership test: "
                            f"'__contains__' takes no argument, got "
                            f"{self.compat.call_type_text(left_type)}",
                            expr)
                    if taker is not None and takes_needle(taker):
                        self._check_needle_at(taker, left_type, expr)
                    # Declaring a member @readonly helps only at a variant
                    # the needle alone can reach.
                    hint = self.calls.readonly_fill_note(
                        [o for o in contains_overloads if takes_needle(o)],
                        [left_type], pick.type_subst)
                    raise self.ctx.error(
                        f"Type mismatch in membership test: "
                        f"expected {expected_str}, got "
                        f"{self.compat.call_type_text(left_type)}{hint}",
                        expr,
                    )
            # Tuple literal membership: x in (1, 2, 3) -> x == 1 || x == 2 || x == 3
            if isinstance(right_type, TupleType) and isinstance(expr.right, TpyTupleLiteral):
                for et in right_type.element_types:
                    # C++ would wrap a constant past int64 beside a signed
                    # number, so such a one still has to fit.
                    if are_numbers(left_type, et) and not any(
                            is_number_literal(t)
                            and own_number_type(t) == BIGINT
                            for t in (left_type, et)):
                        continue
                    if not self.compat.is_type_compatible(left_type, et) \
                       and not self.compat.is_type_compatible(et, left_type):
                        raise self.ctx.error(
                            f"Tuple element type "
                            f"'{self.compat.call_type_text(et)}' is not "
                            f"compatible with membership test type "
                            f"'{self.compat.call_type_text(left_type)}'",
                            expr)
                return BOOL
            # Right side must be iterable (intrinsically or via NativeIterable protocol)
            helper = IterableHelper(self.ctx)
            if helper.is_type_iterable(right_type):
                # For string containers, LHS must be str or char
                if is_any_str_type(right_type):
                    if not (is_any_str_type(left_type) or is_char_type(left_type)):
                        raise SemanticError(
                            f"Cannot check '{left_type}' membership in str (expected str or char)",
                            expr.loc
                        )
                else:
                    # Non-string collections compare each ITERATED element
                    # (a dict's key, not its value) with ==.
                    elem_type = helper.get_iterable_element_type_or_none(
                        right_type)
                    if elem_type is not None:
                        equatable = NominalType("Equatable", is_protocol=True)
                        # Any width a pending leaf settles to compares alike.
                        if not self.protocols.type_conforms_to_protocol(
                                leaves_as_numbers(elem_type), equatable):
                            raise self.ctx.error(
                                f"'in' requires element type '{elem_type}' to "
                                f"conform to 'Equatable' (no '__eq__' method)",
                                expr)
                    # With no `__contains__`, `x in h` iterates h: an
                    # implicit `h.__iter__()` call, as a `for` over it is.
                    # A readonly haystack is not rejected here (the readonly
                    # rule for an implicit `__iter__` is an open decision).
                    self._needle_landing(expr, left_type, right_type)
                    iter_recv = unwrap_readonly(right_type)
                    if (isinstance(iter_recv, NominalType)
                            and iter_recv.is_user_record):
                        _record_iter_receiver_mutation(
                            self.ctx, expr.right, iter_recv)
                    leaf = self._contains_leaf(right_type, expr.left,
                                               left_type)
                    if leaf is not None:
                        # A list literal's element compared with the
                        # operand must hold it, as a looked-up key must.
                        expr.left = self.pend.pass_at_leaf(
                            expr.left, left_type, leaf, "membership test")
                # The test pulls the haystack, each step a call when it runs
                # TPy code.
                if record_iteration_pull(self.ctx, expr.right, right_type):
                    self.narrowing.invalidate_for_code_run()
                self.ctx.consume_traversal(expr.right, expr)
                return BOOL
            raise self.ctx.error(f"Cannot use '{op_spelling(expr.op)}' with non-iterable type {right_type}", expr)

        # Logical operators: Python semantics returns an operand, not bool.
        if expr.op in ("&&", "||"):
            return self._logical_op_result_type(expr, left_type, right_type,
                                                declared_slot)

        # IntEnum arithmetic: coerce to underlying type, delegate to standard binop
        if expr.op in ("+", "-", "*", "//", "%"):
            int_enum_side = None
            other_side = None
            if is_int_enum_type(left_effective):
                int_enum_side = left_effective
                other_side = right_effective
            elif is_int_enum_type(right_effective):
                int_enum_side = right_effective
                other_side = left_effective
            if int_enum_side is not None:
                if is_int_enum_type(other_side):
                    if not same_class(other_side, int_enum_side):
                        raise self.ctx.error(
                            "Cannot mix arithmetic between '{}' and '{}'".format(
                                *self.ctx.type_pair(int_enum_side, other_side)),
                            expr,
                        )
                if (is_int_enum_type(other_side) or isinstance(other_side, IntLiteralType)
                        or is_fixed_int_type(other_side) or is_big_int_type(other_side)):
                    # Coerce IntEnum operands to underlying type so standard
                    # FixedInt binop resolution (with checked arithmetic) handles it
                    expr.int_enum_coercion = int_enum_side
                    if is_int_enum_type(left_effective):
                        left_effective = enum_info_of(left_effective).underlying_type
                    if is_int_enum_type(right_effective):
                        right_effective = enum_info_of(right_effective).underlying_type
                    # Fall through to standard binop resolution below

        # IntLiteral + IntLiteral -> IntLiteral (stays unresolved until context determines type)
        if isinstance(left_effective, IntLiteralType) and isinstance(right_effective, IntLiteralType):
            # Keep Python-style true division semantics for all-literal integer
            # expressions regardless of default-int setting.
            if expr.op == "div":
                if result := self.decide_operator(self.operators.resolve_binop(
                        BIGINT, expr.op, BIGINT, loc_node=expr), expr):
                    expr.resolved_binop = result
                    self.calls.commit_unpicked_writes(expr)
                    return result.method.return_type
                return FLOAT
            literal_result = fold_int_constant(expr.op, left_effective.value, right_effective.value)
            if literal_result is None and int_constant_too_wide(
                    expr.op, left_effective.value, right_effective.value):
                # Too wide to fold here: an `int`, computed at run time.
                if result := self.decide_operator(self.operators.resolve_binop(
                        BIGINT, expr.op, BIGINT, loc_node=expr), expr):
                    expr.resolved_binop = result
                    self.calls.commit_unpicked_writes(expr)
                return BIGINT
            resolved_int = (
                self.ctx.default_int_for_literal(IntLiteralType(literal_result))
                if literal_result is not None
                else self.ctx.default_int_type
            )
            # Still resolve for codegen (bitwise ops need cpp template).
            if result := self.decide_operator(self.operators.resolve_binop(
                    resolved_int, expr.op, resolved_int, loc_node=expr), expr):
                expr.resolved_binop = result
                self.calls.commit_unpicked_writes(expr)
            return IntLiteralType(literal_result)

        # Protocol-typed operands - look up the dunder method in the protocol
        # For Self in protocols, Self binds to the protocol itself when used as a value type
        if is_protocol_type(left_effective):
            method_name = builtin_modules.BINOP_TO_METHOD.get(expr.op)
            if method_name:
                return_type = self.protocols.lookup_protocol_method_return(
                    left_effective,
                    method_name,
                    [right_effective],
                )
                if return_type is not None:
                    return return_type

        # Arithmetic/bitwise operators - use registry
        if result := self.decide_operator(self.operators.resolve_binop(
                left_effective, expr.op, right_effective, loc_node=expr), expr):
            expr.resolved_binop = result
            self.calls.commit_unpicked_writes(expr)
            if not (expr.none_left or expr.none_right):
                scope = (dunder_scope[0] if dunder_scope is not None
                         and any(result.method.root is d.root
                                 for d in dunder_scope[1]) else None)
                self._receive_dunder_operand(expr, result, left_type,
                                             right_type, scope)
            # Check if divisor is provably non-zero for div/mod elision
            if expr.op in ("//", "%"):
                self._check_divisor_non_zero(expr)
            # List concat produces a list -- mark pending literals as mutated
            # (the concat stub returns Own[list[T]]; unwrap to see the list)
            if is_list(unwrap_own(result.method.return_type)):
                self._mark_list_concat_operands_mutated(expr, left_effective, right_effective)
            return result.method.return_type

        raise SemanticError(
            f"Invalid operand types for '{op_spelling(expr.op)}': "
            f"{self.compat.call_type_text(left_type)} and "
            f"{self.compat.call_type_text(right_type)}"
            f"{self.operator_readonly_note(left_type, expr.op, right_type, expr)}",
            expr.loc,
        )

    def operator_readonly_note(self, left_type: TpyType, op: str,
                               right_type: TpyType,
                               loc_node: 'TpyExpr | TpyStmt | None' = None,
                               ) -> str:
        """`dunder_steps_note` for binary operator `op` no step takes, over
        the steps the resolver tries (`binop_steps`)."""
        return self.dunder_steps_note(self.operators.binop_steps(
            left_type, op, right_type, loc_node))

    def dunder_steps_note(self, steps: 'Iterable[DunderStep]') -> str:
        """': <facts>' for an operator none of the resolver's `steps` takes:
        the members filling a `@readonly` requirement without the
        declaration that a step's variants meet at its operand
        (`readonly_fill_facts`); "" when none does."""
        facts: list[str] = []
        for step in steps:
            facts += self.protocols.readonly_fill_facts(
                self.operators.step_overloads(step), typed_source([step.operand]),
                {k: v for k, v in step.subst.items()
                 if isinstance(v, TpyType)})
        return readonly_fill_note(facts)

    def decide_operator(self, result: 'ResolvedBinop | OperatorAmbiguity | None',
                        loc_node: TpyExpr | TpyStmt) -> 'ResolvedBinop | None':
        """The operator resolver's answer where the analysis decides the
        operator: a tie in the dunder set that answers is the call's
        ambiguity error."""
        if isinstance(result, OperatorAmbiguity):
            raise self.ctx.ambiguity_error(self.compat.ambiguous_overload_text(
                result.method_name, result.candidates), loc_node)
        if isinstance(result, ResolvedBinop) and result.wide_literal is not None:
            self.ctx.default_int_for_literal(
                result.wide_literal, warn_node=loc_node, operand=True)
        return result

    def _resolve_comparison(self, expr: TpyBinOp, left: TpyType,
                            right: TpyType,
                            operand_types: 'tuple[TpyType, TpyType] | None' = None,
                            ) -> None:
        """The comparison method (__eq__, __lt__, etc.) codegen renders.
        `operand_types` are the operands' own types where they differ from
        the ones the method is resolved at (`left`, `right`); None where an
        operand is read through a nullable one, which keeps the operator's
        own render."""
        record = operand_types is not None
        lt, rt = operand_types or (left, right)
        result = self.decide_operator(self.operators.resolve_binop(
            left, expr.op, right, loc_node=expr), expr)
        if result is None:
            return
        received = record and self._receive_dunder_operand(expr, result, lt, rt)
        if expr.op == "!=" and result.method.name == "__eq__":
            # No __ne__: `!=` is the negated __eq__. Kept when it is a
            # record's, whose operator is the call, when the method can't
            # use raw C++ != (a native freestanding function), when the
            # variant is named (its call is the operator,
            # `FunctionInfo.variant_cpp_name`), or when C++ would pick among
            # the variants of a set sharing one operator
            # (`FunctionInfo.reresolved_by_cpp`) again.
            if not (received or result.method.native_function
                    or result.method.variant_cpp_name is not None
                    or result.method.reresolved_by_cpp):
                return
        expr.resolved_binop = result
        self.calls.commit_unpicked_writes(expr)

    def _needle_landing(self, expr: TpyBinOp, left_type: TpyType,
                        haystack: TpyType) -> None:
        """A native membership test compares the needle with each element
        by value: with union elements, as the member the needle lands in,
        which the check records at the needle's boundary."""
        elem = IterableHelper(self.ctx).get_iterable_element_type_or_none(
            haystack)
        if (elem is None or union_members(elem) is None
                or union_members(left_type) is not None
                or not self.ctx.slot_step_commits()
                # A needle no member takes is simply absent.
                or not self.compat.is_type_compatible(
                    left_type, unwrap_readonly(elem))):
            return
        self.compat.check_type_compatible(
            left_type, unwrap_readonly(elem), "membership test",
            loc=expr.loc, source_expr=expr.left,
            boundary=boundary_of(expr, "left"))

    def receive_dunder_operand(self, operand: TpyExpr, operand_type: TpyType,
                               result: ResolvedBinop,
                               scope: 'OpenCallArgs | None' = None, *,
                               boundary: 'Boundary | None' = None,
                               ) -> TpyExpr | None:
        """A record's operator dunder answers as the explicit call to it
        (`answers_as_call`): `operand`, the one at its parameter, is
        received as that call's argument (`CallAnalyzer.receive_winner_args`,
        with the call's open `scope` when it scored the operand), so the
        operator's C++ takes it at the variant sema picked. The received
        operand, or None where the operator keeps its own render (a
        builtin's dunder, a promoted / widened operand)."""
        method = result.method
        if (result.promotion is not None or result.widens_operand
                or len(method.params) != 1
                or result.receiver_type is None):
            return None
        # The operand is an argument of the dunder whichever way the
        # operator renders: a subclass instance there takes the upcast's
        # lost-override warning, as at a call. Sema resolves the left
        # operand's dunder first, while Python asks a right operand of a
        # subclass first (`plain == sub`).
        param = self.operators.received_params(result)[0]
        actual = unwrap_readonly(unwrap_own(unwrap_ref_type(operand_type)))
        expected = unwrap_readonly(unwrap_ref_type(param.type))
        if (isinstance(actual, NominalType)
                and isinstance(expected, NominalType)
                and self.ctx.registry.is_subclass_of(actual, expected)):
            self.compat.warn_lost_override_arg(
                actual, expected,
                self.calls.param_label(method.root, param.name),
                operand, None)
        if not answers_as_call(result.receiver_type):
            # A builtin's iterating parameter (`xs += it`) traverses the
            # operand as the explicit call's argument does.
            self.calls.consume_at_iterating_slot(operand, param.type,
                                                 operand)
            return None
        args = [operand]
        self.calls.receive_winner_args(
            scope, args, [operand_type],
            self.operators.received_params(result), method.root,
            boundaries=[boundary])
        return args[0]

    def _receive_dunder_operand(self, expr: TpyBinOp, result: ResolvedBinop,
                                left_type: TpyType, right_type: TpyType,
                                scope: 'OpenCallArgs | None' = None) -> bool:
        """`receive_dunder_operand` at a binary operator: the right operand,
        the left one for a reflected dunder, converted in place. Whether it
        was received; an operand read through a nullable one
        (`optional_safe_eq`) keeps the operator's own render."""
        if expr.optional_safe_eq:
            return False
        receiver = result.receiver_of(expr.left, expr.right)
        if receiver is expr.left:
            received = self.receive_dunder_operand(
                expr.right, right_type, result, scope,
                boundary=boundary_of(expr, "right"))
            if received is not None:
                expr.right = received
        else:
            received = self.receive_dunder_operand(
                expr.left, left_type, result, scope,
                boundary=boundary_of(expr, "left"))
            if received is not None:
                expr.left = received
        if received is None:
            return False
        # Received as the explicit call's argument, so recorded as that
        # call's: the operand it passes, the receiver it runs on.
        self.calls.commit_facts(
            expr, result.method,
            CallOperands(result.method, receiver, [received]),
            receiver=receiver, receiver_type=result.receiver_type)
        return True

    def _pending_binop(self, expr: TpyBinOp, left_type: TpyType,
                       right_type: TpyType,
                       ) -> TpyType | tuple[TpyType, TpyType] | None:
        """Type a binary operation over a pending numeric operand and defer
        choosing its operator to the settle. Against a record's one operator
        method, the operand is an argument to its parameter: the operand
        pair to analyze the ordinary way comes back, the conversion into the
        parameter deferred. None when the pair has neither typing, after
        settling the pending operands so the ordinary analysis goes on over
        concrete types."""
        # The late resolution reads the operands exactly as the typing does.
        lt, rt = (self.pend.literal_operand(strip_int(t))
                  for t in (left_type, right_type))
        result = self.pending_binop_result(expr.op, lt, rt, expr)
        if result is None:
            # The explicit call's receiver, so with its access; a comparison
            # keeps its own route (`OperatorResolver._computing_class`).
            whole = ((lt, rt) if expr.op in builtin_modules.COMPARE_TO_REFLECTED_METHOD else
                     tuple(t if is_pending_num(t) else w for t, w in
                           ((lt, left_type), (rt, right_type))))
            as_arg = self._pending_dunder_operand(expr, *whole)
            if as_arg is not None:
                return as_arg
            what = f"an operand of '{op_spelling(expr.op)}'"
            for e, t in ((expr.left, lt), (expr.right, rt)):
                if isinstance(t, PendingNumType):
                    self.pend.force(e, t, what)
            return None
        if expr.op in ("//", "%"):
            # A range fact reads the flow state of this point, not the settle's.
            self._check_divisor_non_zero(expr)
        self.pend.defer(expr, (lt, rt),
                        lambda ts: self._resolve_binop_late(expr, *ts, result))
        return result

    def _pending_dunder_operand(self, expr: TpyBinOp, lt: TpyType,
                                rt: TpyType) -> tuple[TpyType, TpyType] | None:
        """(left, right) with the pending side replaced by the numeric
        parameter of the other side's operator method, as the ordinary
        resolution picks it at the type the pending side has so far; its
        conversion into that parameter is deferred as an argument's is. None
        when that resolution finds no such method."""
        pending_left = isinstance(lt, PendingNumType)
        record_side = rt if pending_left else lt
        record = strip_int(record_side)
        if not (isinstance(record, NominalType) and record.is_user_record):
            return None
        pending, operand = ((lt, expr.left) if pending_left
                            else (rt, expr.right))
        known = self.pend.known_type(pending)
        resolved = (self.operators.resolve_binop(known, expr.op, record_side,
                                                 loc_node=expr)
                    if pending_left else
                    self.operators.resolve_binop(record_side, expr.op, known,
                                                 loc_node=expr))
        # A speculative probe: a tie is raised by the ordinary analysis.
        if (not isinstance(resolved, ResolvedBinop)
                or len(resolved.method.params) != 1):
            return None
        param = resolved.method.params[0].type
        if not receives_pending(param):
            return None
        self.pend.check(pending, param, f"operand of '{op_spelling(expr.op)}'",
                        CoercionContext.ARG, operand)
        return (param, rt) if pending_left else (lt, param)

    def pending_binop_result(self, op: str, lt: TpyType, rt: TpyType,
                             loc_node: TpyExpr | TpyStmt) -> TpyType | None:
        """The type of `lt op rt` with one side pending, None when the pair
        is not two numbers. A comparison is a bool as ever; any other
        operation is typed by its operator, resolved the ordinary way at the
        types the operands have so far -- and a result in the family of a
        pending operand stays pending, the wider of the operands, so it
        follows them as they settle."""
        other = rt if isinstance(lt, PendingNumType) else lt
        if value_family(other) is None:
            return None
        if op in _COMPARE_OPS:
            return BOOL
        lt, rt = self.pend.literal_operand(lt), self.pend.literal_operand(rt)
        resolved = self.operators.resolve_binop(
            self.pend.known_type(lt), op, self.pend.known_type(rt),
            loc_node=loc_node)
        # A speculative typing: a tie is raised once the operator is chosen.
        if not isinstance(resolved, ResolvedBinop):
            return None
        result = strip_int(resolved.method.return_type)
        pending_families = {t.is_float for t in (lt, rt)
                            if isinstance(t, PendingNumType)}
        if value_family(result) not in pending_families:
            return result
        if resolved.result_ignores_operand:
            receiver, operand = (rt, lt) if resolved.is_reverse else (lt, rt)
            # A literal receiver took the operand's type, which it follows;
            # a pending one is followed itself. A settled receiver's result
            # is its dunder's (`int8 << count` computes in the default int).
            if isinstance(receiver, IntLiteralType):
                return operand
            return receiver if isinstance(receiver, PendingNumType) else result
        joined = pending_join(lt, rt)
        return (self._floor_at_result(joined, result) if joined is not None
                else None)

    def _floor_at_result(self, pending: TpyType, result: TpyType) -> TpyType:
        """The type of an operation over pending operands typed `pending`
        (their join): floored at the operator's result where it computes
        wider than its operands (an 8/16-bit one in the default int)."""
        if result == self.pend.known_type(pending):
            return pending
        return pending_join(pending, result) or result

    def _resolve_binop_late(self, expr: TpyBinOp, left: TpyType,
                            right: TpyType, typed: TpyType) -> None:
        """The operator of a binary operation whose pending operands have
        settled, chosen as the ordinary analysis would have. Its result has
        to be the type the operation was typed with, which its consumers
        already took."""
        if expr.op in _COMPARE_OPS:
            self._resolve_comparison(expr, left, right, (left, right))
            return
        result = self.decide_operator(self.operators.resolve_binop(
            left, expr.op, right, loc_node=expr), expr)
        if result is None:
            raise self.ctx.error(
                f"Invalid operand types for '{op_spelling(expr.op)}': "
                f"{self.compat.call_type_text(left)} and "
                f"{self.compat.call_type_text(right)}", expr)
        self.pend.check_late_result(expr, f"'{op_spelling(expr.op)}'",
                                    result.method.return_type, typed)
        expr.resolved_binop = result
        self.calls.commit_unpicked_writes(expr)
        self.ctx.expr_types[expr] = result.method.return_type
        record_operator(self.ctx, expr, late=True)

    def _check_subscript_bounds_safe(self, expr: TpySubscript) -> None:
        """Set bounds_safe when the index is provably in [0, len(obj))."""
        index = expr.index
        obj = expr.obj
        if not isinstance(index, TpyName) or not isinstance(obj, TpyName):
            return
        index_range = self.ctx.func.value_ranges.get(index.name)
        is_safe = (
            index_range is not None
            and index_range.is_non_negative()
            and index_range.is_bounded_by_len(obj.name)
        )
        expr.bounds_safe = is_safe
        if expr.loc:
            self.ctx.subscript_bounds_facts[(expr.loc.line, obj.name)] = is_safe

    def _check_divisor_non_zero(self, expr: TpyBinOp) -> None:
        """Set divisor_non_zero when the divisor is provably != 0."""
        right = expr.right
        if isinstance(right, TpyIntLiteral):
            is_safe = right.value != 0
            expr.divisor_non_zero = is_safe
            return
        if not isinstance(right, TpyName):
            return
        divisor_range = self.ctx.func.value_ranges.get(right.name)
        is_safe = divisor_range is not None and divisor_range.non_zero
        expr.divisor_non_zero = is_safe
        if expr.loc:
            self.ctx.div_zero_facts[(expr.loc.line, right.name)] = is_safe

    def _mark_list_concat_operands_mutated(
        self, expr: TpyBinOp, left_type: TpyType, right_type: TpyType,
    ) -> None:
        """Mark PendingListType operands as mutated so they resolve to list, not Array."""
        for sub_expr, sub_type in ((expr.left, left_type), (expr.right, right_type)):
            mark_pending_list_mutated(self.ctx, sub_expr, sub_type)

    def _analyze_chained_compare(self, expr: TpyChainedCompare) -> TpyType:
        """Analyze a chained comparison (a < b < c, etc.)."""
        pairs: list[TpyBinOp] = []
        prev = expr.left
        branch: Branch | None = None
        for i, (op, comp) in enumerate(zip(expr.ops, expr.comparators)):
            # Only the first two operands always evaluate; every later
            # comparator sits behind a compare that has to pass, and goes on
            # from what that one proved.
            pair = TpyBinOp(prev, op, comp, loc=expr.loc, cond_right=i >= 1)
            # A middle operand is evaluated once, as the previous pair's
            # right side: this pair meets it through its record.
            if branch is None:
                self.analyze_expr(pair)
                branch = self.branch_states(pair)
            else:
                self.init.restore(branch.on_true)
                with self._runs_conditionally():
                    self.analyze_expr(pair)
                branch = branch.then(self.branch_states(pair))
            pairs.append(pair)
            prev = comp
        expr.pairs = pairs
        assert branch is not None
        self._record_branches(expr, branch)
        return BOOL

    def _analyze_unaryop(self, expr: TpyUnaryOp) -> TpyType:
        """Analyze a unary operation."""
        expr.none_operand = None
        if expr.op == "!":
            # A `not` whose value is used tests the value its operand
            # selects; under a test it jumps on each operand.
            value_not = not any(n is expr for n in self.ctx.truth_ok_node)
            operand_type = self.analyze_condition(
                expr.operand, selected_by=expr if value_not else None,
                commit=value_not)
            self._branches[expr] = (
                self.ctx.func, self.branch_states(expr.operand).negated())
        else:
            with self.pend.sink(expr.operand):
                operand_type = self.analyze_expr(expr.operand)
            if is_pending_num(operand_type):
                pending = strip_int(operand_type)
                # Typed by its operator at the type the operand has so far;
                # a result of the operand's family stays pending with it.
                resolved = self.operators.resolve_unaryop(
                    self.pend.known_type(pending), expr.op, loc_node=expr)
                if resolved is None:
                    operand_type = self.pend.force(
                        expr.operand, pending,
                        f"an operand of '{op_spelling(expr.op)}'")
                else:
                    result = strip_int(resolved.method.return_type)
                    typed = (pending if value_family(result) == pending.is_float
                             else result)
                    if typed is pending:
                        typed = self._floor_at_result(pending, result)
                    self.pend.defer(
                        expr, (pending,),
                        lambda ts: self._resolve_unaryop_late(expr, ts[0], typed))
                    return typed
        effective_type = unwrap_ref_type(operand_type)
        if isinstance(effective_type, OwnType):
            effective_type = effective_type.wrapped

        # Value optionals in unary arithmetic/bitwise ops use runtime checks
        # unless flow already narrowed them to non-Optional.
        if expr.op in ("-", "~") and isinstance(effective_type, OptionalType) and effective_type.inner.is_value_type():
            effective_type = effective_type.inner
            expr.none_operand = NoneUse(NoneUseKind.OPERAND,
                                        op=op_spelling(expr.op))
            self.ctx.warning(OPTIONAL_NONE_ACCESS_WARNING, expr)

        # `not` admits every operand `if` and `bool()` admit: its operand
        # was analyzed as a truth test above, which checks it.
        if expr.op == "!":
            return BOOL

        # Float types support unary negation and plus
        if is_any_float_type(effective_type):
            if expr.op in ("-", "+"):
                if result := self.operators.resolve_unaryop(effective_type, expr.op, loc_node=expr):
                    expr.resolved_unaryop = result
                    self.calls.commit_unpicked_writes(expr)
                # A negated literal is the negative literal, so a range check
                # judges and names the value as written.
                if (expr.op == "-" and isinstance(effective_type, FloatLiteralType)
                        and effective_type.value is not None):
                    return FloatLiteralType(-effective_type.value)
                return effective_type

        # IntEnum: unary negation is the underlying type's (an 8/16-bit one
        # yields the default int). resolved_unaryop stays None: the operand
        # renders through its own cast (`-static_cast<U>(p)`), unchecked
        # (BUGS.md#int-enum-negation-unchecked).
        if is_int_enum_type(effective_type) and expr.op == "-":
            underlying = enum_info_of(effective_type).underlying_type
            neg = self.operators.resolve_unaryop(underlying, "-", loc_node=expr)
            return neg.method.return_type if neg is not None else underlying

        # IntLiteralType special cases - preserve literal nature when possible
        if isinstance(effective_type, IntLiteralType):
            if expr.op == "-":
                # Still resolve for codegen (needs cpp template)
                if result := self.operators.resolve_unaryop(effective_type, expr.op, loc_node=expr):
                    expr.resolved_unaryop = result
                    self.calls.commit_unpicked_writes(expr)
                neg = -effective_type.value if effective_type.value is not None else None
                return IntLiteralType(neg)
            if expr.op == "+":
                if result := self.operators.resolve_unaryop(effective_type, expr.op, loc_node=expr):
                    expr.resolved_unaryop = result
                    self.calls.commit_unpicked_writes(expr)
                return effective_type
            if expr.op == "~":
                # Still resolve for codegen (needs cpp template)
                if result := self.operators.resolve_unaryop(effective_type, expr.op, loc_node=expr):
                    expr.resolved_unaryop = result
                    self.calls.commit_unpicked_writes(expr)
                inv = ~effective_type.value if effective_type.value is not None else None
                return IntLiteralType(inv)

        # Use registry for unary operators
        if result := self.operators.resolve_unaryop(effective_type, expr.op, loc_node=expr):
            expr.resolved_unaryop = result
            self._commit_unaryop(expr, effective_type)
            return result.method.return_type

        raise self.ctx.error(unary_operand_message(expr.op, operand_type), expr)

    def _resolve_unaryop_late(self, expr: TpyUnaryOp, operand: TpyType,
                              typed: TpyType) -> None:
        result = self.operators.resolve_unaryop(operand, expr.op, loc_node=expr)
        if result is None:
            raise self.ctx.error(unary_operand_message(expr.op, operand),
                                 expr)
        self.pend.check_late_result(expr, f"unary '{op_spelling(expr.op)}'",
                                    result.method.return_type, typed)
        expr.resolved_unaryop = result
        self._commit_unaryop(expr, operand)
        self.ctx.expr_types[expr] = result.method.return_type

    def _commit_unaryop(self, expr: TpyUnaryOp, operand: TpyType) -> None:
        """A record's unary dunder answers as the explicit call to it
        (`answers_as_call`), so it records that call's facts on its operand,
        the receiver, as a binary operator's dunder does
        (`_receive_dunder_operand`); a builtin's commits its writes."""
        result = expr.resolved_unaryop
        if result is None or not answers_as_call(operand):
            self.calls.commit_unpicked_writes(expr)
            return
        self.calls.commit_facts(
            expr, result.method,
            CallOperands(result.method, expr.operand, []),
            receiver=expr.operand, receiver_type=unwrap_qualifiers(operand))

    def _validate_comparison(self, expr: TpyBinOp, left_type: TpyType,
                             right_type: TpyType) -> None:
        """Error when comparing user record types that lack the relevant
        dunder: the left record's own, or the reflected one of a record on
        the right (`3 < g` asks `g.__gt__`), as Python tries them."""
        dunder = builtin_modules.BINOP_TO_METHOD.get(expr.op)
        reflected = builtin_modules.COMPARE_TO_REFLECTED_METHOD.get(expr.op)
        if not dunder or not reflected:
            return
        sides = [(t, d) for t, d in ((left_type, dunder), (right_type, reflected))
                 if answers_as_call(t)]
        if not sides:
            return
        for check_type, name in sides:
            record = self.ctx.registry.get_record_for_type(check_type)
            if record is None or self.operators.receiver_dunders(
                    record, name, printed=True):
                return
        check_type, name = sides[0]
        if name == "__ne__":
            msg = (f"Comparison '!=' on '{check_type}': "
                   f"no '__ne__' or '__eq__' method defined")
        else:
            msg = (f"Comparison '{op_spelling(expr.op)}' on '{check_type}': "
                   f"no '{name}' method defined")
        self.ctx.emit_error(msg, expr)

    def get_deref_target_type(self, typ: TpyType, is_readonly: bool = False) -> TpyType | None:
        """If typ has __deref__(), return resolved return type. Else None."""
        return self.type_ops.get_deref_target_type(typ, is_readonly=is_readonly)

    def _try_find_field(self, typ: TpyType, expr: TpyFieldAccess) -> TpyType | None:
        """Try to find a field on typ. Returns field type or None."""
        if is_basic_slice_type(typ):
            if expr.field in ("start", "stop"):
                return OptionalType(INT32)
            return None
        if is_slice_type(typ):
            if expr.field in ("start", "stop", "step"):
                return OptionalType(INT32)
            return None

        if isinstance(typ, NominalType) and typ.is_record:
            record = self.ctx.registry.receiver_record(typ)
            if not record:
                return None
            # Multi-base same-name ambiguity: when the child doesn't declare
            # the field itself and more than one direct-parent branch reaches
            # it, unqualified access could silently pick the first hit --
            # reject instead so the user disambiguates via `BaseN.field`.
            child_owns_field = any(f.name == expr.field for f in record.fields)
            if not child_owns_field and len(record.parents) > 1:
                branches = self.protocols.find_field_parent_branches(record, expr.field)
                if len(branches) > 1:
                    names = ", ".join(branches)
                    first, second = branches[0], branches[1]
                    raise self.ctx.error(
                        f"Ambiguous field '{expr.field}' inherited from {{{names}}} "
                        f"in '{record.name}'; use '{first}.{expr.field}' "
                        f"or '{second}.{expr.field}'",
                        expr,
                    )
            type_subst = self.type_ops.build_type_substitution(typ)
            field_info = self.protocols.lookup_record_field(record, expr.field)
            if field_info:
                expr.native_field_name = field_info.native_name
                return self.type_ops.field_type_at(field_info.type, type_subst)
            # Check properties (getter access)
            prop = self.protocols.lookup_record_property(record, expr.field)
            if prop is not None:
                prop = self.type_ops.substitute_property(prop, type_subst)
                expr.resolved_property = prop
                return prop.type
            # Class constant fallback for instance-side reads (`obj.X`,
            # `self.X`); codegen emits the declaring class's qualified name
            # regardless of which class the user accessed through.
            return self._lookup_class_constant_owner(record, expr)

        if isinstance(typ, TypeParamRef):
            bound = self.type_ops.get_type_param_bound(typ)
            if bound is not None and is_protocol_type(bound):
                protocol_info = protocol_info_of(bound)
                if protocol_info:
                    for field_name, field_type in protocol_info.fields or []:
                        if field_name == expr.field:
                            type_subst: dict[str, TpyType] = {"Self": typ}
                            if protocol_info.type_params and bound.type_args:
                                type_subst.update(dict(zip(protocol_info.type_params, bound.type_args)))
                            resolved = self.type_ops.substitute_types(field_type, type_subst)
                            return resolved
                    raise self.ctx.error(f"Protocol '{bound.name}' has no field '{expr.field}'", expr)

        return None

    def _type_member_access(
        self, expr: TpyFieldAccess, owner: SymbolBinding,
    ) -> TpyType | None:
        """`expr.field` read off the class or enum `owner` that `expr.obj`
        names: an enum member, an ancestor's field from a subclass method,
        a class constant. None leaves the access to the value path."""
        if owner.kind == SymbolKind.ENUM:
            enum_type = owner.info
            if expr.field in enum_info_of(enum_type).members:
                expr.enum_member_of = enum_type
                return enum_type
            companion = self.ctx.registry.receiver_record(enum_type)
            if (companion is not None
                    and companion.get_method_overloads(expr.field)):
                raise self.ctx.error(
                    f"'{enum_type.name}.{expr.field}' is a method; an enum "
                    f"method cannot be used as a value yet -- call it",
                    expr)
            raise self.ctx.error(
                f"Enum '{enum_type.name}' has no member '{expr.field}'", expr)
        unbound = self._try_unbound_self_field_access(expr, owner.info)
        if unbound is not None:
            return unbound
        return self._class_constant_access_on_record(expr, owner.info)

    def _lookup_class_constant_owner(
        self, record: RecordInfo, expr: TpyFieldAccess,
    ) -> TpyType | None:
        """Resolve `expr.field` against `record.class_constants`, walking
        `mro_ancestors` to the declaring ancestor when not declared directly.
        Sets `expr.class_constant_owner` to the *declaring* record so codegen
        emits `<declaring_qname>::<member>` regardless of the access path.
        """
        owner = self.ctx.registry.find_class_constant_owner(record, expr.field)
        if owner is None:
            return None
        # Multi-base same-name ambiguity: mirror the instance-field check in
        # `_try_find_field` so C3 linearization doesn't silently pick one
        # branch when more than one parent contributes the constant.
        if owner is not record and len(record.parents) > 1:
            branches = self.protocols.find_class_constant_parent_branches(record, expr.field)
            if len(branches) > 1:
                names = ", ".join(branches)
                first, second = branches[0], branches[1]
                raise self.ctx.error(
                    f"Ambiguous class constant '{expr.field}' inherited from {{{names}}} "
                    f"in '{record.name}'; use '{first}.{expr.field}' "
                    f"or '{second}.{expr.field}'",
                    expr,
                )
        # Phase 9: a class constant on a generic class is per-instantiation
        # in C++ (`C<T>::X`), so codegen needs the concrete (or template-scope)
        # type args at the access site. We get them from the receiver's type
        # only when the receiver is a direct instance of the generic owner.
        # Inheritance with fixed type-args (`class Child(C[int32]): pass;
        # obj: Child; obj.X`) loses the args at the receiver-record level
        # and is deferred -- reject for now with a clear hint.
        if owner.type_params and owner is not record:
            raise self.ctx.error(
                f"class constant '{expr.field}' on generic class "
                f"'{owner.name}' cannot be accessed through subclass "
                f"'{record.name}'; access through an instance of "
                f"'{owner.name}[...]' instead",
                expr,
            )
        expr.class_constant_owner = owner
        self.ctx.note_final_read(expr)
        return owner.class_constants[expr.field].type

    def _class_constant_access_on_record(
        self, expr: TpyFieldAccess, record_info: RecordInfo,
    ) -> TpyType | None:
        """Class-constant resolution given a pre-resolved record. Shared by the
        bare-name path (`Foo.CONST`) and the module-qualified path
        (`m.Foo.CONST`)."""
        # Phase 9: bare-class access on a generic class can't render the
        # parameterized qname (no type args at the access site), so reject
        # and point the user at instance access. `Class[int32].X` syntax
        # for class-level access on a parameterized generic is not yet
        # supported either.
        if record_info.type_params and expr.field in record_info.class_constants:
            raise self.ctx.error(
                f"cannot access class constant '{expr.field}' on generic "
                f"class '{record_info.name}' through the bare class name; "
                f"access through an instance instead "
                f"(e.g. `{record_info.name}[T_args]().{expr.field}`)",
                expr,
            )
        return self._lookup_class_constant_owner(record_info, expr)

    def _try_unbound_self_field_access(
        self, expr: TpyFieldAccess, record_info: RecordInfo,
    ) -> TpyType | None:
        """Handle `BaseN.field` accessing an ancestor subobject's field.

        Returns the resolved field type, or None when the access is not an
        unbound-self form (not inside an instance method, or BaseN doesn't
        resolve to a known record) so the caller can fall through to the
        regular field-access path.
        """
        current_rec_parse = self.ctx.record_ctx.record
        current_fn = self.ctx.func.current_function
        if (current_rec_parse is None
                or current_fn is None
                or not isinstance(current_fn, TpyFunction)
                or not current_fn.is_method
                or current_fn.is_staticmethod):
            return None
        current_rec = self.ctx.registry.get_record(current_rec_parse.name)
        if current_rec is None:
            return None

        # Walk BaseN's own MRO so `B.foo` resolves a field B inherits from
        # its own parent, matching Python's `B.foo` semantics.
        field_info = self.protocols.lookup_record_field(record_info, expr.field)
        if field_info is None:
            return None

        # BaseN has the field but isn't an ancestor: the user clearly meant
        # unbound-self, so emit a targeted error rather than letting the
        # caller fall through to a generic "can't treat class as value".
        if not self.ctx.registry.is_subclass_of_record(current_rec, record_info):
            raise self.ctx.error(
                f"'{record_info.display_name}' is not an ancestor of '{current_rec.display_name}'; "
                f"cannot access '{record_info.display_name}.{expr.field}' here",
                expr,
            )

        parent_type, type_subst = self.protocols.resolve_ancestor_instantiation(
            current_rec, record_info)
        field_type = self.type_ops.field_type_at(field_info.type, type_subst)

        # Readonly self propagates into non-value reads so writes through
        # the result are rejected and references come back const.
        if current_fn.declared_readonly:
            field_type = make_readonly(field_type)

        expr.unbound_self_parent_type = parent_type
        expr.native_field_name = field_info.native_name
        return make_ref(field_type)

    def receiver_is_value(self, obj: TpyExpr) -> bool:
        """Whether the receiver `obj` of a field access is a value the
        access reads a field of, rather than a module or a class it names
        a member of."""
        return (self.ctx.module_named_by(obj) is None
                and self.ctx.type_ref(obj) is None)

    def _analyze_field_access(self, expr: TpyFieldAccess) -> TpyType:
        """Analyze a field access."""
        # Decided afresh: an overload trial may have analyzed this node
        # under an Optional receiver the winner does not have.
        expr.none_use = None
        # A filled default's read is spelled by its stamp alone.
        if expr.default_fill:
            if expr.enum_member_of is not None:
                return expr.enum_member_of
            self.ctx.note_final_read(expr)
            return referent_type(
                self.ctx, module_var=expr.module_var_access,
                class_owner=expr.class_constant_owner, member=expr.field)
        # A member read (`C.K`, `m.X`, `Color.RED`, `C().v`, a property) is
        # no compile-time constant leaf: refused in a constant initializer
        # before the member's type, which may still be deduced, is read.
        reads = self.ctx.func.constant_reads
        if reads is not None:
            self.ctx.refuse_constant_read(reads, None, expr)
        if not self.receiver_is_value(expr.obj):
            if self.ctx.module_named_by(expr) is not None:
                raise self.ctx.error(
                    f"'{'.'.join(name_path(expr) or ())}' is not a variable", expr)
            # A module variable: `sys.argv`, `pkg.sub.X`.
            module_name = self.ctx.module_named_by(expr.obj)
            if module_name is not None:
                module_info = self.ctx.registry.get_module(module_name)
                if module_info is not None and expr.field in module_info.variables:
                    if isinstance(expr.obj, TpyFieldAccess):
                        expr.module_var_access = (module_name, expr.field)
                    var = module_info.variables[expr.field]
                    self.ctx.note_final_read(expr)
                    return var.type

            # A class used as a value is not one, spelled bare (`Outer`) or
            # through a path (`m.Outer`, `Outer.Inner`).
            if self.ctx.type_ref(expr) is not None:
                raise self.ctx.error(
                    f"'{'.'.join(name_path(expr) or ())}' is not a variable", expr)
            # A member of the class or enum the receiver names: `Color.RED`,
            # `m.Outer.Kind.A`, `Outer.Inner.K`, `Base.field` from a subclass.
            owner = self.ctx.type_ref(expr.obj)
            if owner is not None:
                member = self._type_member_access(expr, owner)
                if member is not None:
                    if isinstance(expr.obj, TpyFieldAccess):
                        expr.obj.names_type = owner
                    return member
                path = name_path(expr)
                if path is not None and not self.ctx.class_has_member(owner, expr.field):
                    raise self.ctx.error(self.ctx.type_path_miss(path, "a class", expr.loc), expr)

        obj_type = self.analyze_expr(expr.obj)

        # Unwrap transparent wrappers
        is_readonly_obj = readonly_access(obj_type)
        actual_type = repr_shape(obj_type)
        if isinstance(actual_type, OptionalType):
            if actual_type.inner.is_value_type():
                raise self.ctx.error(f"Cannot access field '{expr.field}' on type {obj_type}", expr)
            self.ctx.warning(OPTIONAL_NONE_ACCESS_WARNING, expr)
            expr.none_use = NoneUse(NoneUseKind.ATTR, attr=expr.field)
            actual_type = actual_type.inner

        # Pending generic instance: field access is not allowed until resolved
        if isinstance(actual_type, PendingGenericInstanceType):
            raise self.ctx.error(
                f"Cannot access field '{expr.field}' on '{actual_type.record_name}' "
                f"until its type arguments are resolved; call a constraining method first "
                f"or add explicit type arguments to the constructor",
                expr,
            )

        # Enum instance property access: c.name -> StrView (a view into
        # EnumUtil's static member-name storage -- safe to hold; owned sinks
        # copy via the standard view->owned machinery), c.value -> underlying type
        if is_enum_type(actual_type):
            if expr.field == "name":
                return STRVIEW
            elif expr.field == "value":
                return enum_info_of(actual_type).underlying_type
            # A property of the enum's companion falls through to the record
            # lookup below; a plain method read is not a value yet.
            companion = self.ctx.registry.receiver_record(actual_type)
            if (companion is not None
                    and self.protocols.lookup_record_property(companion, expr.field) is not None):
                pass
            elif companion is None or not companion.get_method_overloads(expr.field):
                raise self.ctx.error(
                    f"Enum value of type '{actual_type.name}' has no attribute '{expr.field}'. "
                    f"Use '{actual_type.name}.{expr.field}' to access enum members", expr)
            else:
                raise self.ctx.error(
                    f"'{expr.field}' is a method of enum '{actual_type.name}'; "
                    f"an enum method cannot be used as a value yet -- call it",
                    expr)

        # Deref chain loop -- resolves through Ptr (mutable and readonly) and any Deref[T] type
        current_type = actual_type
        deref_depth = 0
        while deref_depth <= 8:
            result = self._try_find_field(current_type, expr)
            if result is not None:
                if deref_depth > 0 and isinstance(actual_type, PtrType):
                    obj_key = expr_to_narrowing_key(expr.obj)
                    if obj_key is not None:
                        if obj_key in self.ctx.func.non_null_ptr_vars:
                            expr.ptr_non_null = True
                        if expr.loc:
                            self.ctx.ptr_deref_facts[
                                (expr.loc.line, obj_key)
                            ] = expr.ptr_non_null
                        # Post-access narrowing: a successful deref here means
                        # the pointer is non-null for *subsequent statements*;
                        # queued for flush at statement boundary rather than
                        # applied immediately to avoid unsafe elision between
                        # unspecified-order siblings in the same expression.
                        self.ctx.func.pending_non_null_ptr_vars.add(obj_key)
                    if not expr.ptr_non_null and expr.none_use is None:
                        expr.none_use = NoneUse(NoneUseKind.ATTR,
                                                attr=expr.field,
                                                through_ptr=True)
                # Class constants emit `<owner_qname>::<member>` ignoring
                # `obj` past its None check, so deref state,
                # ownership-from-self, and field-path narrowing don't apply.
                if expr.class_constant_owner is not None:
                    return make_ref(result)
                expr.deref_depth = deref_depth
                expr.deref_receiver_type = current_type if deref_depth else None
                # Apply field path narrowing (e.g. after `if obj.field is not None:`)
                field_key = expr_to_narrowing_key(expr)
                if field_key is not None:
                    narrowed = self.ctx.func.narrowed_types.get(field_key)
                    if narrowed is not None:
                        result = narrowed
                # Readonly protects the receiver's own storage: a non-value
                # field read through it is readonly, narrowed or not (the
                # narrow proves the payload present, it does not lift the
                # receiver's readonly). A `Ptr` / `Span` field is a
                # value-typed handle, so it is not wrapped -- what it points
                # at keeps the access its type argument gives it.
                if is_readonly_obj:
                    result = make_readonly(result)
                if (expr.resolved_property_getter is not None
                        and not expr.is_write_target):
                    # A property read IS the getter call, so it becomes one --
                    # here, at the END of the read analysis, because everything
                    # above still reads the node as a field access: the
                    # deref/narrowing block and the field-path narrowing key
                    # spell `obj.prop` off `expr.field`. From this point on
                    # every position answers for it at its call arm, with no
                    # property-specific code.
                    record_member_instantiation(
                        self.ctx, expr.resolved_property_getter,
                        current_type, expr)
                    become_method_call(
                        expr, method=expr.field, args=[],
                        fi=expr.resolved_property_getter)
                return make_ref(result)

            if is_readonly_obj:
                check_readonly_deref_hop(
                    self.ctx, self.type_ops.deref_method(current_type, True),
                    expr.obj if deref_depth == 0 else None, expr)
            deref_target = self.get_deref_target_type(
                current_type, is_readonly=is_readonly_obj)
            if deref_target is None:
                break
            # __deref__() may return readonly[T]; unwrap and propagate
            # readonly so field access enforces const semantics.
            if isinstance(deref_target, ReadonlyType):
                is_readonly_obj = True
                deref_target = deref_target.wrapped
            current_type = deref_target
            deref_depth += 1

        # D16 dynamic-attribute fallback: if the receiver is a record with
        # __getattr__ reachable via MRO, route the access through the dunder
        # as a synthesized method call (parallel to property routing). Fires
        # only after the static-resolution + deref loop has failed.
        if isinstance(actual_type, NominalType) and actual_type.is_record:
            dyn_result = self._try_dyn_getattr(actual_type, expr, obj_type)
            if dyn_result is not None:
                return make_ref(dyn_result)
            hint = ""
            missing_in = self.ctx.registry.get_record_for_type(actual_type)
            if (missing_in is not None and missing_in.is_return_exception
                    and any(f.name == expr.field
                            for anc in self.ctx.registry.iter_ancestor_records(missing_in)
                            for f in anc.fields)):
                # CPython reads it off the thrown Exception base.
                hint = (f": a return-only exception (ReturnException) carries "
                        f"only the fields it declares; declare '{expr.field}' "
                        f"on '{actual_type.name}' to use it")
            raise self.ctx.error(
                f"Record '{actual_type.name}' has no field '{expr.field}'{hint}", expr)
        raise self.ctx.error(f"Cannot access field '{expr.field}' on type {obj_type}", expr)

    def _try_dyn_getattr(self, typ: NominalType, expr: TpyFieldAccess,
                         obj_type: TpyType) -> TpyType | None:
        """D16 Phase 1: try routing `obj.field` through __getattr__.

        Returns the dunder's substituted return type (and stashes the
        synthesized TpyMethodCall on `expr.dyn_getattr_call`) if the
        receiver's class has `__getattr__` via MRO; None otherwise.
        """
        record = self.ctx.registry.get_record_for_type(typ)
        if record is None:
            return None
        overloads, _ = self.protocols.lookup_record_method_overloads(
            record, "__getattr__")
        if not overloads:
            return None
        # Delegate to method-call analysis so @readonly enforcement, mutation
        # propagation, and call-edge recording all fire uniformly. Returns
        # the (substituted) dunder return type. Bypassing this path was the
        # original D16 v1 review gap.
        getter_call = TpyMethodCall(
            obj=expr.obj,
            method="__getattr__",
            args=[TpyStrLiteral(value=expr.field)],
            loc=expr.loc,
        )
        ret_type = self.analyze_expr(getter_call)
        expr.dyn_getattr_call = getter_call
        return ret_type

    def _materialize_narrowing_element_coercion(
        self, elem: TpyExpr, actual: TpyType,
        expected: TpyType, ctx_msg: str, target_is_storage_form: bool,
    ) -> tuple[TpyExpr, bool]:
        """`compat.materialize_fresh_value` for an element of an aggregate
        literal whose caller holds no resolved coercion (the tuple-literal
        hint path, which validates the element against the whole tuple
        afterwards): the node to store back, and whether the element
        converts to `expected`. A slot step that does not commit
        (`SemanticContext.slot_step_commits`) decides the conversion only.
        Caller-side validation still rejects genuinely incompatible
        elements."""
        # A literal's element slot owns what it is handed, so a borrow-only
        # rule does not apply here.
        coercion = resolve_coercion(
            unwrap_own(actual), unwrap_own(expected), CoercionContext.INIT,
            sink_owns=True)
        if not self.ctx.slot_step_commits():
            return elem, coercion is not None and coercion.builds_fresh_value
        node = self.compat.materialize_fresh_value(
            elem, actual, expected, ctx_msg, coercion,
            CoercionContext.INIT,
            target_is_storage_form=target_is_storage_form)
        return node, node is not elem

    def _join_fixed_int_peers(
        self, nodes: list[TpyExpr], types: list[TpyType],
        expected: TpyType | None, ctx_label: str,
    ) -> TpyType | None:
        """The join of a container literal's scalar fixed-int peers of
        different widths, each narrower peer converted into it at the literal
        (as an annotated wider element type converts it); None, touching
        nothing, unless every peer is a fixed int or an int literal and two
        widths differ. A tuple peer keeps its per-element types."""
        fixed = [t for t in types if is_fixed_int_type(t)]
        if len(set(fixed)) < 2 or not all(
                is_fixed_int_type(t) or isinstance(t, IntLiteralType)
                for t in types):
            return None
        if expected is not None and is_fixed_int_type(expected):
            fixed.append(expected)
        # Over the whole set, not folded pairwise into the per-element
        # unify: `(int8, uint8, int16)` joins although its first pair has no
        # common type.
        join = join_numeric(fixed)
        if join is None:
            return None
        self._materialize_fresh_value_elements(nodes, types, join, ctx_label)
        # A widening C++ applies implicitly leaves the node as it is, and the
        # helper retypes only a node it wrapped; every fixed peer widens into
        # the join, so each is of the join's type from here.
        for i, t in enumerate(types):
            if is_fixed_int_type(t):
                types[i] = join
        return join

    def _materialize_fresh_value_elements(
        self, nodes: list[TpyExpr], types: list[TpyType],
        expected: TpyType | None, ctx_label: str,
    ) -> None:
        """Spell a fresh-value element coercion onto each element of a set /
        dict literal analysed against a slot, retyping the element to the slot
        it converts into. The array literal does this inside its contextual
        per-element check; the set and dict literals have no such pass, so
        without it their elements peer-unify to the SOURCE type and the decl
        rejects a value the same slot takes elsewhere (`{s[0]}` at `set[str]`,
        where `[s[0]]` at `list[str]` compiles)."""
        if expected is None:
            return
        for i, elem_type in enumerate(types):
            nodes[i], converts = self._materialize_narrowing_element_coercion(
                nodes[i], elem_type, expected, f"{ctx_label} {i + 1}",
                target_is_storage_form=True)
            if converts:
                types[i] = expected

    def _warn_storage_element_copy(self, elem: TpyExpr, elem_type: TpyType,
                                   boundary: 'Boundary') -> None:
        """A reference-type container-literal element is stored by value (the
        container owns its elements -- storage form), so an lvalue source is
        copied, diverging from CPython aliasing. Fire the same diagnostic the
        `.append`/`.insert` path emits, routed through check_type_compatible's
        T -> Own[T] branch (which returns no coercion node -- the warning and
        last-use/copy() suppression are the only effects). A value type,
        rvalue, copy(), or last-use auto-move does not warn. A generic element
        reaches the same path: the verdict is unknowable here, so -- like
        `.append` -- it is recorded and answered at the instantiation.
        The copy is the committed slot's record of the literal or
        comprehension holding `elem` (`SemanticContext.slot_step_commits`).
        The slot of the place at `boundary` is the container's element,
        known once its type settles (`element_slots.element_slot`)."""
        # The element slot keeps the access the container stores at.
        slot = unwrap_own(unwrap_ref_type(elem_type))
        take(self.compat, boundary, elem, OwnType(slot))
        if not self.ctx.slot_step_commits():
            return
        bare = unwrap_ref_type(unwrap_own(unwrap_readonly(elem_type)))
        # Not gated on has_pointer_repr_element: a literal's members come back
        # Own-wrapped (storage form, not pointer-repr), so the dispatch unwraps
        # per member rather than testing the tuple type as a whole.
        if isinstance(bare, TupleType):
            self.compat.warn_storage_tuple_copy(elem, bare, "owned storage")
            return
        if bare.is_value_type():
            return
        self.compat.check_unobserved_call_copy(elem, bare, "owned storage")
        # Its fresh check is the literal's, against the declared element
        # (`stored_elem_type`).
        self.compat.check_type_compatible(
            slot, OwnType(slot), "container literal element",
            elem.loc, source_expr=elem, fresh_decided=True)

    def _analyze_array_literal(
        self, expr: TpyArrayLiteral, expected: SlotHint | None = None
    ) -> TpyType:
        """Analyze an array literal [expr, expr, ...]

        In function-local contexts, returns a PendingListType that will be
        resolved to Array or list based on usage (mutation, parameter passing).
        In global/module context, returns ListType directly.

        Args:
            expected_elem: When provided (from a type annotation or return type hint),
                each element is checked against this type instead of against the first
                element. Enables mixed-type literals like [int32(1), None] when the
                annotation is list[int32 | None].
        """
        if not expr.elements:
            if not is_body_like_scope(self.ctx.func.current_function):
                raise self.ctx.error("Empty array literal requires explicit type annotation", expr)
            # Empty list with no annotation -- create PendingListType with unknown
            # element type. The element type will be inferred from subsequent usage
            # (e.g. .append(v), xs[i] = v, param context, return context).
            literal_id = self.literal_id_for(expr)
            info = ListLiteralInfo(
                literal_id=literal_id,
                expr=expr,
                element_type=UNKNOWN_ELEMENT,
                size=0,
                is_mutated=True,  # empty list is always list, never Array
            )
            self.keep_literal(info)
            typ = PendingListType(UNKNOWN_ELEMENT, 0, literal_id)
            self.ctx.set_expr_type(expr, typ)
            return typ

        expected_elem = _expected_of(expected)
        # Analyze all elements, propagating expected type as hint when available
        if expected is not None:
            elem_types = [self.analyze_at_slot(e, expected, CoercionContext.INIT)
                          for e in expr.elements]
        else:
            elem_types = [self.analyze_expr(e) for e in expr.elements]

        # Strip OwnType wrappers -- _apply_own_wrapper marks non-last-use
        # refs as Own[T], but element type compatibility must compare the
        # underlying types (codegen handles the move/copy distinction).
        elem_types = [unwrap_own(t) for t in elem_types]
        elem_types = [self.compat.stored_elem_type(e, t, expected_elem)
                      for e, t in zip(expr.elements, elem_types)]

        # As for a dict or set literal: an element the hint would convert
        # keeps its own type, and the literal is joined like an unhinted one.
        if self._converting_element(elem_types, expected) is not None:
            expected_elem = None
        if expected_elem is not None:
            # Contextual mode: check each element against expected element type
            first_type = expected_elem
            for i, elem_type in enumerate(elem_types, 1):
                if elem_type == expected_elem:
                    continue
                # Subclass coercion excluded: storing Child in list[Base] silently
                # slices objects (same invariance as dict/set). A covariant-generic
                # wrapper upcast (Box[Dog] -> Box[Pet]) is exempt -- it's a
                # representation-preserving converting move, not slicing -- and
                # falls through to check_type_compatible below (which the append
                # path already uses).
                if (isinstance(elem_type, NominalType) and elem_type.is_user_record
                        and isinstance(expected_elem, NominalType) and expected_elem.is_user_record
                        and not self.compat.is_covariant_generic_upcast(elem_type, expected_elem)):
                    exp_s, act_s = self.ctx.type_pair(expected_elem, elem_type)
                    raise self.ctx.error(
                        f"List literal element {i} has type {act_s}, "
                        f"incompatible with annotated element type {exp_s}", expr
                    )
                try:
                    coercion = self.compat.check_type_compatible(
                        elem_type, expected_elem,
                        f"array literal element {i}",
                        expr.loc,
                        source_expr=expr.elements[i - 1],
                        coercion_ctx=CoercionContext.INIT,
                        target_is_storage_form=True,
                        boundary=boundary_of(expr, "elements", i - 1),
                    )
                except SemanticError:
                    if self.pend.list_cells(elem_type) is not None:
                        # The refusal names the list and its annotation.
                        raise
                    exp_s, act_s = self.ctx.type_pair(
                        expected_elem, self.compat.diag_type(elem_type))
                    raise self.ctx.error(
                        f"List literal element {i} has type {act_s}, "
                        f"incompatible with annotated element type {exp_s}", expr
                    )
                expr.elements[i - 1] = self.compat.materialize_fresh_value(
                    expr.elements[i - 1], elem_type, expected_elem,
                    f"array literal element {i}", coercion,
                    CoercionContext.INIT, target_is_storage_form=True,
                    boundary=boundary_of(expr, "elements", i - 1))
        else:
            # Inferred mode: check all elements against first element's type
            first_type = elem_types[0]
            # Keep IntLiteralType so array can coerce to either int32 or BigInt based on context
            int_join = self._join_fixed_int_peers(
                expr.elements, elem_types, None, "array literal element")
            if int_join is not None:
                first_type = int_join

            for i, elem_type in enumerate(elem_types[1:], 2):
                # Literal-aware unification (int/float literals, tuples, nested
                # pending containers); the demotion hook inside converges jagged
                # pending lists -- bare or wrapped in a tuple -- to one C++ type.
                verdict = join_inferred_value_types(
                    first_type, elem_type, self._unify_literal_types)
                if verdict.outcome is JoinOutcome.JOINED:
                    first_type = verdict.joined
                    continue
                if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
                    if self._hint_gave_float(verdict, expr.elements[:i],
                                             expected):
                        first_type = (first_type if verdict.int_first
                                      else elem_type)
                        continue
                    raise self.ctx.error(literal_mix_message(
                        verdict, "List literal has mixed types", "element",
                        i, elem_type, first_type, expr.elements[:i],
                        self._name_target_annotation(
                            expr, lambda f: f"list[{f}]")), expr)
                # Nested lists with IntLiteralType elements are compatible
                if (is_list(first_type) and is_list(elem_type) and
                    isinstance(first_type.element_type, IntLiteralType) and
                    isinstance(elem_type.element_type, IntLiteralType)):
                    continue
                if elem_type != first_type:
                    ft = str(self.compat.diag_type(
                        self._resolve_literal_type(first_type)))
                    et = str(self.compat.diag_type(
                        self._resolve_literal_type(elem_type)))
                    common = smallest_common_int(first_type, elem_type)
                    # A union of an unresolved literal or of an optional
                    # value is not an annotation the literal fits.
                    spellable = not any(
                        contains_pending_leaf(t) or isinstance(
                            unwrap_readonly(t), (OptionalType, NoneType))
                        for t in (first_type, elem_type))
                    if not spellable:
                        joined = ""
                    elif readonly_object(first_type) or readonly_object(elem_type):
                        # A union does not mix readonly and mutable
                        # members: the readonly slot takes both.
                        bf = self._user_type_name(unwrap_readonly(first_type))
                        be = self._user_type_name(unwrap_readonly(elem_type))
                        joined = (f"readonly[{bf}]" if bf == be
                                  else f"readonly[{bf} | {be}]")
                    else:
                        joined = f"{ft} | {et}"
                    advice = (f"; convert to one type, e.g. "
                              f"{python_type_name(common)}(...) "
                              f"on each element" if common is not None
                              else f". Use a type annotation like "
                                   f"list[{joined}]" if joined else "")
                    raise self.ctx.error(
                        f"List literal has mixed types: element {i} is {et}, "
                        f"but earlier elements are {ft}{advice}", expr
                    )

        # Only user-written literals warn: a compiler-synthesized literal has
        # no source loc and its copies aren't user-controllable. An `Any` element slot already warns via the
        # dedicated copies-into-Any path -- don't double-warn.
        if expr.loc is not None and not isinstance(expected_elem, AnyType):
            for i, (elem, et) in enumerate(zip(expr.elements, elem_types)):
                self._warn_storage_element_copy(
                    elem, et, boundary_of(expr, "elements", i))

        size = len(expr.elements)

        # Global context (no current function) -> ListType (std::vector)
        # Keep IntLiteralType to allow coercion to int32 when annotation is present.
        # A container owns its elements; the pending list below normalizes its
        # own element (`PendingContainerType`), this concrete one is built here.
        if self.ctx.func.current_function is None:
            return make_list(owned_element_type(first_type))

        # Function-local context -> create PendingListType for deferred resolution
        literal_id = self.literal_id_for(expr)

        info = ListLiteralInfo(
            literal_id=literal_id,
            expr=expr,
            element_type=first_type,
            size=size,
            is_global=self.ctx.is_top_level
        )
        self.keep_literal(info)

        return PendingListType(first_type, size, literal_id)


    # -- await -----------------------------------------------------------

    def _analyze_await(self, expr: TpyAwait) -> TpyType:
        """Analyze `await x`.

        v1 (Commit 3 of PR 3) supports statically-resolvable awaits only:
        the operand must be a direct call to a known async def. Type-erased
        awaits (Awaitable[T] params, Task[T], unions) lower via
        AsyncFrameBase<T> in PR 4.

        The await expression's type is the awaited async def's declared
        return type. The compiler tags the TpyAwait node with
        `awaited_async_func` so codegen can resolve the sub-coroutine
        struct and emit the in-frame `std::optional<__SubCoro>` field.
        """
        cur = self.ctx.func.current_function
        if not (isinstance(cur, TpyFunction) and cur.is_async):
            raise self.ctx.error(
                "'await' is only allowed inside an `async def` function body; "
                "use asyncio.run(coro) at the top level to drive a coroutine",
                expr)
        # Two supported v1 shapes:
        # 1. Inline: operand is a direct call to a known async def.
        # 2. Erased: operand has type Task[T] (heap-allocated frame).
        operand = expr.value
        # Analyzing the call resolves it (a set's variant, a generic async
        # def's substituted signature) onto `resolved_function_info`.
        operand_type = self.analyze_expr(operand)
        # The awaited frame runs across the suspension: what its operand
        # keeps of fresh values lives that long, as a compound head's does.
        keep_head_arguments(self.ctx, operand)
        async_fi = (operand.resolved_function_info
                    if isinstance(operand, TpyCall) else None)
        if (async_fi is not None and async_fi.is_async
                and not async_fi.is_callable_value):
            expr.awaited_inline = True
            # Frame Send/Sync: the sub-coro is stored inline in this frame
            self.ctx.func.current_awaited_subframes.append(async_fi.root)
            inner = self._unwrap_awaitable_return(async_fi.return_type)
            expr.await_result_is_borrow = async_result_aliases(
                async_fi.async_inner_return, inner)
            return inner

        # Type-erased path. Supported v1 erased forms:
        #   - tpy.Task[T]            (heap-erased coroutine frame)
        #   - asyncio.Future[T]      (manual-completion awaitable)
        #   - any record type with `poll(self, w: Waker) -> Poll[T]`
        #     (structural Awaitable -- supports user-written awaitables
        #     alongside hand-written awaiter types).

        # Method-call shape: `await obj.method()`, an async one inlined like
        # a free call.
        if isinstance(operand, TpyMethodCall):
            mfi = operand.resolved_function_info
            if mfi is not None and mfi.is_async:
                expr.awaited_inline = True
                owner_type = self.method_call_receiver_type(operand)
                if owner_type is not None:
                    expr.awaited_method_owner_type = coro_struct_owner(
                        mfi.owning_type_qname, owner_type,
                        self.ctx.registry)
                if mfi.return_type is not None:
                    self.ctx.func.current_awaited_subframes.append(mfi)
                    inner = self._unwrap_awaitable_return(mfi.return_type)
                    expr.await_result_is_borrow = async_result_aliases(
                        mfi.async_inner_return, inner)
                    return inner
        # An Own[Task[T]] rvalue (e.g. `await asyncio.create_task(...)`)
        # is a valid await operand -- strip the Own[] before structural
        # matching so the inner Task[T] / Awaitable conformance check fires.
        # A readonly operand is not an awaitable: the frame's sub-awaitable
        # slot has no readonly form.
        unwrapped = unwrap_own(unwrap_ref_type(operand_type))
        if isinstance(unwrapped, NominalType):
            # Bound coroutine handle (owned-erased Own[Cancellable[T]]
            # local/param): erased await through the protocol's virtual
            # __poll__. Single-use: the handle is consumed, so a later
            # read (second await, create_task) is a compile error --
            # CPython's runtime "cannot reuse already awaited coroutine"
            # surfaced at compile time.
            # Concrete coroutine handle (zero-alloc representation): the
            # await polls the handle's own frame slot in place -- no
            # sub-future field, no allocation. Must precede the erased
            # branch below (ConcreteCoroType carries the same qname).
            if isinstance(unwrapped, ConcreteCoroType):
                if not isinstance(operand, TpyName):
                    raise self.ctx.error(
                        "await of a coroutine-handle expression must be "
                        "a named binding; bind it to a variable first",
                        expr)
                self._check_coro_await_consume(operand, expr)
                expr.awaited_prebuilt_slot = operand.name
                # Erased-equivalent conservative frame classification.
                self.ctx.func.current_awaited_subframes.append(None)
                self._mark_await_operand_mutated(operand)
                expr.await_result_is_borrow = unwrapped.result_is_borrow
                return unwrapped.type_args[0]
            # Cancellable only: the structural Awaitable[T] has no @dynamic
            # C++ base to poll through, so it stays rejected below.
            if (unwrapped.is_protocol
                    and unwrapped.qualified_name() == qnames.CANCELLABLE
                    and len(unwrapped.type_args) == 1
                    and isinstance(unwrapped.type_args[0], TpyType)):
                expr.awaited_task_inner = unwrapped.type_args[0]
                # Erased frame: sema cannot classify the stored frame -- non-Send.
                self.ctx.func.current_awaited_subframes.append(None)
                self._mark_await_operand_mutated(operand)
                if isinstance(operand, TpyName):
                    self._check_coro_await_consume(operand, expr)
                return unwrapped.type_args[0]
            inner, poll_is_readonly, poll_fi = self._extract_awaitable_inner(unwrapped)
            if inner is not None:
                if isinstance(inner, TpyType):
                    expr.awaited_task_inner = inner
                    # Erased awaitable (Task / Future / structural): sema
                    # cannot classify the stored frame -- non-Send.
                    self.ctx.func.current_awaited_subframes.append(None)
                    # `await x` polls `x.__poll__(waker)`; a non-readonly
                    # __poll__ mutates the awaitable, so awaiting a durable
                    # operand mutates its root. Mark it -- otherwise a method
                    # whose only self-touch is `await self` / `await self.f`
                    # would record its receiver unwritten although the
                    # mutating __poll__ writes it.
                    # Acceptance reads the declaration whatever the effect.
                    if poll_fi is not None:
                        check_implicit_readonly_receiver(
                            self.ctx, operand, poll_fi, "__poll__", operand,
                            record=False)
                    if not poll_is_readonly:
                        self._mark_await_operand_mutated(operand)
                    return inner
        raise self.ctx.error(
            "await operand must be a direct call to an async def, a "
            "Task[T] / Future[T], or a value of a type with a "
            "`__poll__(self, waker: Waker) -> Own[Poll[T]]` method",
            expr)

    def _check_coro_await_consume(self, operand: TpyName, expr: TpyAwait) -> None:
        """Awaiting a bound coroutine consumes it: an await that may run
        again would re-poll a finished coroutine."""
        self.ctx.consume_name(operand, ConsumeCause.AWAIT, expr)
        # Awaiting an Own[Cancellable[T]] PARAM is consumption -- without
        # this the never-consumed-Own-param warning false-positives.
        self.ctx.mark_own_param_consumed(operand.name)

    def _mark_await_operand_mutated(self, operand) -> None:
        """`await x` is, for mutation purposes, an `x.__poll__(waker)` call
        on a non-readonly `__poll__`. An rvalue operand (fresh coro from
        `await f()`) has no durable root to credit, but a readonly one still
        rejects. With no `__poll__` FunctionInfo (a coroutine handle) the
        mark is eager.
        """
        if not origin_shared(self.ctx, operand):
            check_implicit_readonly_receiver(self.ctx, operand, None,
                                             "__poll__", operand, record=False)
            return
        operand_type = self.ctx.get_expr_type(operand)
        bare = (unwrap_readonly(unwrap_own(unwrap_ref_type(operand_type)))
                if operand_type is not None else None)
        # The frame rules count an awaited frame's writes at the calls that
        # built it.
        credit_implicit_receiver_call(self.ctx, operand, bare, None, "__poll__",
                                      operand, record=False)

    def _unwrap_awaitable_return(self, ret_type: 'TpyType') -> 'TpyType':
        """Strip `Awaitable[T]` / `Cancellable[T]` wrapping from an async
        def's return type. Cancellable is the post-registration shape of
        every async-def call result; Awaitable is the shape user types
        with just `__poll__` declare. Both unwrap to `T` for `await`, a
        result like any other (`canonical_readonly`)."""
        ret = unwrap_ref_type(ret_type)
        if (isinstance(ret, NominalType)
                and ret.qualified_name() in (qnames.AWAITABLE, qnames.CANCELLABLE)
                and len(ret.type_args) == 1):
            return canonical_readonly(ret.type_args[0])
        return ret

    def _extract_awaitable_inner(
            self, typ) -> 'tuple[TpyType | None, bool, FunctionInfo | None]':
        """Return `(T, poll_is_readonly, __poll__)` if `typ` conforms to
        Awaitable[T], else `(None, True, None)`.

        Structural: any record with `__poll__(self, waker: Waker) -> Own[Poll[T]]`.
        Covers tpy.Task[T] (qname `tpy.Task` -> the @builtin_type stub in
        asyncio._executor), user-defined Future[T] / Event-like types, and
        any other record that satisfies the Awaitable protocol. The Own
        wrapper is required because Poll[T] is @nocopy (v1.2 step 5).

        `poll_is_readonly` is the chosen `__poll__` overload's readonly-ness:
        a non-readonly `__poll__` mutates the awaitable, so awaiting a durable
        operand (`await self` / `await self.field`) mutates the operand's root.
        """
        # Structural: look up the record and check for a __poll__ method
        # whose signature matches Awaitable[T].
        record_info = self.ctx.registry.get_record_for_type(typ)
        if record_info is None:
            return (None, True, None)
        poll_overloads = self.ctx.registry.get_method_overloads_with_parents(
            record_info, "__poll__")
        if not poll_overloads:
            return (None, True, None)
        # Pick the first overload whose return type is Poll[T] for some T,
        # read at the receiver's binding of its declaring record.
        for fi in poll_overloads:
            if isinstance(typ, NominalType):
                _, fi = self.type_ops.bind_inherited_method(fi, typ)
            ret = fi.return_type
            if ret is None:
                continue
            # Poll[T] is @nocopy, so a bare `-> Poll[T]` is a reference
            # return -- skip non-Own returns so the user gets the "no
            # __poll__ method" diagnostic (which prints the correct
            # `Own[Poll[T]]` signature) instead of a C++ build failure.
            ret_outer = unwrap_ref_type(ret)
            if not isinstance(ret_outer, OwnType):
                continue
            ret = unwrap_own(ret_outer)
            if (isinstance(ret, NominalType)
                    and ret._module_qname == qnames.POLL
                    and len(ret.type_args) == 1):
                return (ret.type_args[0], bool(fi.receiver_unwritten), fi)
        return (None, True, None)

    def method_call_receiver_type(self, call) -> 'NominalType | None':
        """The record a method call's method runs on (`method_owner_type`),
        carrying its class-level type args: what names and qualifies the
        call's coroutine or generator frame struct
        (`__coro_<Record>_<method>`)."""
        inner = method_owner_type(call, self.ctx.get_expr_type(call.obj))
        return inner if isinstance(inner, NominalType) else None

    # -- Ternary expression analysis ------------------------------------------

    def _analyze_named_expr(self, expr: TpyNamedExpr) -> TpyType:
        """Analyze walrus operator: (x := expr)."""
        name = expr.target
        binding = self._rebinding_statement(expr)
        if binding is not None:
            return self._analyze_rebinding_walrus(expr, binding)
        # A store into a local whose bindings decide its type takes a value
        # whose type is decided with it -- inside a comprehension too, whose
        # walrus binds the enclosing body's local (PEP 572).
        cell = self.pend.cell_for(name)
        # So does one the value binds first (`(x := (x := v) + 1)`).
        inner = self.pend.value_binds_first(
            name, unbound=(not self.ctx.in_comprehension
                           and self.ctx.func.current_scope.bound_type(name)
                           is None))
        with self.pend.sink(expr.value if cell is not None or inner.joins
                            else None):
            value_type = self.analyze_expr(expr.value)
        if (bound_inside := inner.cell()) is not None:
            cell = bound_inside[0]
        is_global = name in self.ctx.func.global_declarations

        # Resolve pending/literal types for the variable binding
        resolved = value_type
        if isinstance(resolved, IntLiteralType):
            resolved = self.ctx.default_int_for_literal(resolved)
        elif isinstance(resolved, FloatLiteralType):
            resolved = FLOAT
        elif isinstance(resolved, PendingViewType):
            resolved = resolved.family.owned_type

        # Mirror the VarDecl path: a reassigned per-element-Own tuple local takes
        # the unified borrow type (Own[T] element -> T) so the walrus first
        # binding agrees with later rebinds / narrowed accesses, rather than
        # keeping owning storage while an access expects pointer-repr.
        if name in self.ctx.func.current_reassigned_vars:
            resolved = collapse_tuple_own_elements(resolved)

        # Mirror the VarDecl inferred-local type: a binding's local type is
        # Own-stripped (owned-vs-borrow is tracked via owned_locals /
        # stmt_borrow_decls, not by keeping Own[T] as the type). Without this,
        # an lvalue source typed Own[T] (e.g. an owned local) makes
        # unwrap_readonly(resolved).is_value_type() short-circuit the borrow
        # classification below, so the walrus copies into owned storage instead
        # of aliasing the source.
        resolved = unwrap_own(resolved)

        # PEP 572: walrus in comprehension leaks to enclosing function scope
        target_scope = self.ctx.func.current_scope
        target_ns = self.ctx.func.current_ns
        levels = self.ctx.in_comprehension
        while levels > 0 and target_scope.parent is not None:
            target_scope = target_scope.parent
            # The namespace level the scope's matches, so both chains see
            # the binding after the comprehension.
            if target_ns is not None and target_ns.parent is not None:
                target_ns = target_ns.parent
            levels -= 1

        existing = (self.ctx.global_scope.lookup(name) if is_global
                    else target_scope.bound_type(name))
        if existing is not None and self.compat.write_binds_local(name):
            existing = None
        if existing is None and not is_global and self.ctx.in_comprehension:
            # A comprehension's walrus binds the enclosing body's local
            # (PEP 572): a declared one is declared in front of it, as
            # `_rebinding_statement` does for a walrus of the body itself.
            declared = self.stmts.declared_local_type(
                name, unbound_in=target_scope)
            if declared is not None:
                self.stmts.declare_unbound_local(name, declared,
                                                 target_scope, target_ns)
                existing = declared
        if not is_global and self.ctx.in_comprehension:
            self.stmts.record_group_binder(name)
        # The target binds outside this body -- a comprehension's walrus binds
        # the enclosing body's variable, a generator expression's frame the
        # enclosing scope's -- and outlives it, while what an element reaches
        # may die with the source or with one outer iteration; which source
        # a reference comes from is not tracked here.
        if self._walrus_binds_outside(name) and _may_keep_reference(
                existing if existing is not None else resolved):
            raise self.ctx.error(
                f"a walrus inside a comprehension or generator expression "
                f"cannot bind '{name}' to a reference to an object; use a "
                f"`for` loop", expr)

        # A `global`-declared target writes the MODULE variable, like the plain
        # assignment path -- the global lives in `global_scope`, which is not in
        # the function's scope chain, so without this the binding below would
        # define a function-local shadow and the write would be lost.
        if is_global:
            # A comprehension's or generator expression's write of a
            # `global` (a bound one in the body is its binding statement).
            return self._analyze_global_walrus(expr, name, value_type)

        if (existing is not None and self._stepping is expr
                and expr in self.ctx.func.bind_kinds
                and unwrap_readonly(resolved).is_value_type()):
            # This walrus's own slot step: the binding it made takes the
            # type its value completed to.
            target_scope.define(name, resolved)
            if target_ns is not None:
                target_ns.bind_variable(name, resolved)
            return _walrus_result_type(resolved, value_type)

        rebinds = existing is not None
        if cell is not None and existing is not None:
            # One more binding of a local whose type its bindings decide.
            var_type = self.pend.record_binding(cell, value_type, expr.value,
                                                expr)
            if not isinstance(strip_int(value_type),
                              (IntLiteralType, FloatLiteralType)):
                expr.value = self.compat.coerce_expr(
                    expr.value, strip_int(value_type), var_type,
                    f"variable '{name}'", coercion_ctx=CoercionContext.ASSIGN,
                    boundary=boundary_of(expr, "value"))
            resolved = existing
            result_type = existing
        elif existing is not None:
            # A re-analysis of the walrus that introduced the binding, or a
            # comprehension's walrus over the enclosing body's value local
            # (a reference one is refused above): checked as a reassignment.
            value = expr.value
            var_type, expr.value = self.compat.coerce_reassignment(
                name, existing, value_type, expr.value, expr,
                self.stmts.declared_local_type(name))
            self.stmts.check_declared_member_copy(
                name, value, value_type, boundary_of(expr, "value"))
            self.compat.deduction.join_rebind(
                name, existing, var_type, target_scope,
                expr.loc.line if expr.loc else 0)
            existing = var_type
            resolved = existing
            # A re-analysis of the walrus that introduced the binding is
            # checked as a reassignment but keeps its first type.
            result_type = (_walrus_result_type(existing, value_type)
                           if expr in self.ctx.func.bind_kinds else existing)
        else:
            # New binding
            resolved, declared = self.pend.derived_binding(
                name, resolved, expr, loop_head=False)
            record_value(self.ctx, boundary_of(expr, "value"), expr.value,
                         resolved, row="D-walrus", kind=Kind.GAP)
            target_scope.define(name, resolved)
            if target_ns is not None:
                target_ns.bind_variable(name, declared)
            stamp_bind_kind(self.ctx, expr, name, expr.value, resolved,
                            rebind=False)
            # The walrus binds a fresh local, so its literal members take the
            # local sink's copy rule, as the decl `u = (1, (2, c))` does.
            bound_lit = peel_value_wrappers(expr.value)
            bound_tuple = unwrap_readonly(resolved)
            if (isinstance(bound_lit, TpyTupleLiteral)
                    and isinstance(bound_tuple, TupleType)):
                self.compat.check_tuple_literal_members(
                    bound_lit, bound_tuple, TupleSink.LOCAL, "owned storage")
            if (not unwrap_readonly(resolved).is_value_type()
                    and holds_frame_object(resolved)):
                record_frame_binding_roots(
                    self.ctx, name, frame_binding_fact(expr.value, self.ctx), expr)
            result_type = _walrus_result_type(resolved, value_type,
                                              declared=declared)

        if rebinds:
            self.narrowing.update_after_write(name, resolved, value_type,
                                              expr.value)
        # The declaration's binding record (`p = v`), the one every binding
        # of a name takes. Local import: statements imports this module.
        from .statements import record_name_binding
        # Declared first: the binder's escape check reads the target's depth.
        if name not in self.ctx.func.var_scope_depth:
            self.ctx.declare_local(name, target_scope.depth)
        record_name_binding(self, name, resolved,
                            binding_source(self, expr.value),
                            fresh=not rebinds, init_type=value_type,
                            node=expr, statement=False)
        self.ctx.func.definitely_assigned.add(name)
        return result_type

    def _analyze_global_walrus(
        self, expr: TpyNamedExpr, name: str, value_type: TpyType,
    ) -> TpyType:
        """Analyze `(g := v)` where `g` is `global`-declared: a write to the
        module variable, mirroring the var-decl global arm (coerce to the
        global's declared type, no local binding). Codegen keys the matching
        assign-to-global render on `global_declared_vars`."""
        global_type = self.ctx.global_scope.lookup(name)
        if global_type is None:
            raise self.ctx.error(
                f"name '{name}' is not defined at module level", expr)
        inner_global = unwrap_readonly(global_type)
        if global_binds_by_reference(inner_global):
            from .statements import global_rebind_message
            raise self.ctx.error(
                global_rebind_message(name, inner_global), expr)
        _, expr.value = self.compat.coerce_reassignment(
            name, global_type, value_type, expr.value, expr)
        # Mirror the var-decl global arm: the global scope carries the write,
        # the function scope carries the binding reads and narrowing resolve
        # against. Codegen still renders the write against the module variable
        # (it keys on `global_declared_vars`, not on this binding).
        self.ctx.global_scope.define(name, global_type)
        self.ctx.func.current_scope.define(name, global_type)
        self.narrowing.update_after_write(name, global_type, value_type,
                                          expr.value)
        # The write invalidates views and borrows of the global's storage the
        # same way the var-decl path's does -- without this a view pinned to
        # the old string/span survives the rebind unwarned.
        # Local import: statements <-> expressions circular dodge.
        from .statements import _handle_pinned_view_rebind
        self.ctx.mark_all_view_borrowers_mutated(StorageKey.of_name(name))
        _handle_pinned_view_rebind(self.ctx, name, expr)
        bt = self.ctx.func.borrow_tracker
        bt.retarget_storage_borrows(name)
        bt.remove_borrower(name)
        return global_type

    def _rebinding_statement(self, expr: TpyNamedExpr) -> TpyVarDecl | None:
        """The binding statement a walrus whose target is already bound here
        carries (`TpyNamedExpr.binding`), built once; None for a walrus that
        binds its name first (or introduced the binding, re-analyzed)."""
        if expr.binding is not None:
            return expr.binding
        name = expr.target
        if (self.ctx.in_comprehension or self._walrus_binds_outside(name)
                or expr in self.ctx.func.bind_kinds):
            return None
        if name in self.ctx.func.global_declarations:
            bound = self.ctx.global_scope.lookup(name)
        else:
            bound = self.ctx.func.current_scope.bound_type(name)
            if bound is not None and self.compat.write_binds_local(name):
                bound = None
        if bound is None:
            # A declared local (`StatementAnalyzer._declare_group_annotations`)
            # is declared once, at its type, in front of the walrus binding
            # it first; the walrus is then one more store into it.
            declared = self.stmts.declared_local_type(
                name, unbound_in=self.ctx.func.current_scope)
            if declared is None:
                return None
            self.stmts.declare_unbound_local(name, declared)
        self.stmts.record_group_binder(name)
        # The one place a walrus is decided to rebind. A tuple binding table
        # of the body built before now did not see this binding.
        self.ctx.tuple_bindings_by_func.pop(self.ctx.func.current_function,
                                            None)
        return walrus_binding_statement(expr)

    def _analyze_rebinding_walrus(self, expr: TpyNamedExpr,
                                  binding: TpyVarDecl) -> TpyType:
        """A walrus rebinding a bound name is its binding statement `name =
        value` (the statement's checks, conversion and records), evaluated
        for its value: the name as the statement bound it."""
        binding.init = expr.value
        bt = self.ctx.func.borrow_tracker
        enclosing = bt.current_stmt
        # Liveness stamped the walrus; the binding's loans are filed under
        # it.
        binding.live_names_after = expr.live_names_after
        bt.current_stmt = binding
        try:
            self.stmts._analyze_var_decl(binding)
        finally:
            bt.current_stmt = enclosing
        expr.value = binding.init
        # Its value is a read of the name the statement bound (which
        # liveness classified as every name read).
        return self.analyze_expr(walrus_binding_read(expr))

    def _analyze_if_expr(
        self, expr: TpyIfExpr, type_hint: SlotHint | None = None,
        coercion_ctx: CoercionContext | None = None,
    ) -> TpyType:
        """Analyze a ternary conditional: then_expr if condition else
        else_expr. `coercion_ctx` says its value is coerced to the declared
        `type_hint`, in that context."""
        self.analyze_condition(expr.condition)
        self.narrowing.warn_truthy_value_optionals(expr.condition)

        cond = self.branch_states(expr.condition)
        # Decided only when the whole test folds: a test that runs code
        # leaves both arms live, as undecided.
        taken = self.fold(expr.condition)
        holder = self.holder(expr)
        if (taken is not None and holder is not None
                and not _narrows(cond, taken)):
            # Only the live arm runs, and it takes the ternary's place.
            live_field = "then_expr" if taken else "else_expr"
            arm = getattr(expr, live_field)
            self.init.restore(cond.on_true if taken else cond.on_false)
            if type_hint is not None:
                typ = self._analyze_select_operand(arm, type_hint,
                                                   coercion_ctx)
            else:
                with self._forward_fill(expr, arm):
                    typ = self.analyze_expr(arm)
            self._record_branches(expr, self.branch_states(arm))
            self.queue_live_part(holder, expr, arm)
            return typ

        # Both arms are conditionally evaluated; only the condition above is
        # not.
        arms: list[Branch] = []
        arm_types: list[TpyType] = []
        for arm, start in ((expr.then_expr, cond.on_true),
                           (expr.else_expr, cond.on_false)):
            self.init.restore(start)
            with self._runs_conditionally():
                if type_hint is not None:
                    arm_types.append(self._analyze_select_operand(
                        arm, type_hint, coercion_ctx))
                else:
                    with self._forward_fill(expr, arm):
                        arm_types.append(self.analyze_expr(arm))
            arms.append(self.branch_states(arm))
        then_type, else_type = arm_types
        self._record_branches(expr, arms[0].join(arms[1]))

        # Strip Ref/Own from branch types -- these are provenance qualifiers,
        # not part of the result type.  The ternary produces a value.
        then_type = unwrap_own(unwrap_ref_type(then_type))
        else_type = unwrap_own(unwrap_ref_type(else_type))

        verdict = self._select_join(then_type, else_type,
                                    expr.then_expr, expr.else_expr, type_hint)
        common = verdict.joined
        # A truth test takes each arm on its own, so arms with no one value
        # type (an int and a float, or a truth-tested and/or beside a float)
        # leave the ternary a bool.
        truth_test = expr.select_use is not None
        if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
            slot_float = declared_float_slot(
                type_hint.type if type_hint else None)
            if (slot_float is not None
                    and self._slot_converts(verdict, type_hint)):
                common = slot_float
            elif truth_test:
                expr.select_use = SelectUse.TESTED
                return BOOL
            else:
                raise self.ctx.error(select_mix_message(
                    verdict, "conditional expression",
                    self._ternary_rewrite(expr), expr.then_expr,
                    expr.else_expr,
                    self._mix_operand_types(then_type, else_type),
                    expr is self.ctx.name_initializer), expr)
        if common is None:
            t = self._select_default_type(then_type, expr.then_expr)
            e = self._select_default_type(else_type, expr.else_expr)
            if isinstance(e, NoneType):
                common = make_union(t, NoneType())
            elif isinstance(t, NoneType):
                common = make_union(e, NoneType())
            elif truth_test:
                expr.select_use = SelectUse.TESTED
                return BOOL
            else:
                ts, es = self._select_types_for_message(then_type, else_type)
                raise self.ctx.error(
                    f"Incompatible types in ternary expression: "
                    f"'{ts}' and '{es}'", expr)
        self._commit_select(expr, common,
                            (("then_expr", then_type), ("else_expr", else_type)),
                            "ternary branch")
        return common

    def _mix_operand_types(self, a: TpyType,
                           b: TpyType) -> tuple[TpyType, TpyType]:
        """Select operand types as a mix diagnostic spells them: a pending
        container literal as the container it is."""
        return (self._normalize_pending_container(a),
                self._normalize_pending_container(b))

    def _name_target_annotation(
            self, expr: TpyExpr, annotation: Callable[[str], str],
    ) -> Callable[[str], str] | None:
        """`annotation` when `expr` is the whole value of an unannotated
        first binding, the one position a declared type can be offered for."""
        return annotation if expr is self.ctx.name_initializer else None

    @staticmethod
    def _ternary_rewrite(
            expr: TpyIfExpr) -> Callable[[str, str], str] | None:
        cond = operand_spelling(expr.condition)
        if cond is None:
            return None
        return lambda then_s, else_s: f"{then_s} if {cond} else {else_s}"

    def _resolve_literals_with_hint(self, t: TpyType,
                                    slot: SlotHint | None) -> TpyType:
        """Resolve IntLiteralType / FloatLiteralType and pending container types
        inside t using hint as a structural guide. Recurses into TupleType.
        Falls back to default_int / FLOAT when hint doesn't match the literal's
        family, and leaves a pending container pending when it doesn't.

        Mirrors the asymmetric behavior of the bare-literal path: integer
        literals adopt the hint when present (compat-checked downstream),
        float literals only adopt the hint when it's a float type.
        """
        hint = slot.type if slot is not None else None
        # An open part is no authority for the literal's type; its closed
        # parts still are (a tuple's).
        whole = _expected_of(slot)
        # An inferred hint leaves an int an int (`_hint_converts_int`).
        if isinstance(t, IntLiteralType):
            return (whole if whole is not None
                    and not self._hint_converts_int(t, slot)
                    else self.ctx.default_int_for_literal(t))
        if isinstance(t, FloatLiteralType):
            return hint if is_float_type(hint) else FLOAT
        if (whole is not None and self._pending_matches_hint(t, whole)
                and not self._hint_converts_int(t, slot)):
            # The enclosing slot's annotation is the authority for a nested
            # literal's type, one level at a time: the literal's own elements
            # were already checked against the hint's when it was analyzed.
            return hint
        if isinstance(t, TupleType):
            if isinstance(hint, TupleType) and len(t.element_types) == len(hint.element_types):
                elems = tuple(
                    self._resolve_literals_with_hint(
                        et, slot.map(element(k)))
                    for k, et in enumerate(t.element_types)
                )
            else:
                elems = tuple(
                    self._resolve_literals_with_hint(et, None)
                    for et in t.element_types
                )
            return TupleType(elems)
        return t

    def _pending_matches_hint(self, t: TpyType, hint: TpyType) -> bool:
        """Whether an unresolved container literal `t` is the annotated `hint`
        spelled as a literal: the same container category, or a fixed-size list
        literal at an `Array` slot (the one kind mismatch a list literal is
        allowed to resolve to).

        Keyed on the TypeDef category rather than on the pending class, so a
        pending kind and its concrete sibling are matched by the one fact that
        distinguishes containers."""
        if not isinstance(t, PENDING_CONTAINER_TYPES):
            return False
        if not isinstance(hint, NominalType):
            return False
        if isinstance(t, PendingListType) and is_array(hint):
            with self.ctx.probe_slot_scope(ProbeSlot.QUERY):
                return self.type_ops.pending_list_matches_array(t, hint)
        td_t = type_def_of(t)
        td_h = type_def_of(hint)
        return td_t is not None and td_h is not None and td_t.category is td_h.category

    def _unify_literal_types(self, a: TpyType, b: TpyType) -> TpyType | None:
        """Unify two literal/pending element types (int/float literals, tuples,
        nested pending containers) for a homogeneous-container peer-unify. Thin
        wrapper over the shared `typesys.unify_literal_types` so the peer-unify
        and assignability paths share one definition and can't drift.

        Passes the demotion hook so a jagged pending list converges to vector on
        the same traversal -- wherever it sits: bare, or nested in a tuple / dict
        value (the sibling literals must share one C++ element type)."""
        return unify_literal_types(a, b, on_pending_pair=self.compat._demote_pending_pair)

    def _analyze_dict_literal(
        self, expr: TpyDictLiteral,
        key_hint: SlotHint | None = None,
        value_hint: SlotHint | None = None,
    ) -> TpyType:
        """Analyze a dict literal {key: value, ...}"""
        expected_key = _expected_of(key_hint)
        expected_value = _expected_of(value_hint)
        if not expr.keys:
            # Hint from LHS / param / return type pins K, V directly -- no
            # usage-based inference needed.
            if expected_key is not None and expected_value is not None:
                return make_dict(expected_key, expected_value)
            if not is_body_like_scope(self.ctx.func.current_function):
                raise self.ctx.error(
                    "Empty dict literal requires explicit type annotation", expr)
            literal_id = self.literal_id_for(expr)
            info = DictLiteralInfo(
                literal_id=literal_id,
                expr=expr,
                key_type=UNKNOWN_ELEMENT,
                value_type=UNKNOWN_ELEMENT,
            )
            self.keep_literal(info)
            return PendingDictType(UNKNOWN_ELEMENT, UNKNOWN_ELEMENT, literal_id)

        key_types = [self._analyze_and_strip(k, key_hint) for k in expr.keys]
        value_types = [self._analyze_and_strip(v, value_hint)
                       for v in expr.values]
        # A key or value whose int the hint would take as its float keeps
        # its own type: the literal is then joined like an unhinted one.
        if self._converting_element(key_types, key_hint) is not None:
            key_hint = expected_key = None
        value_slot = value_hint
        if self._converting_element(value_types, value_hint) is not None:
            value_hint = expected_value = None

        key_types = [self.compat.stored_elem_type(k, t, expected_key)
                     for k, t in zip(expr.keys, key_types)]
        value_types = [self.compat.stored_elem_type(v, t, expected_value)
                       for v, t in zip(expr.values, value_types)]
        self._materialize_fresh_value_elements(
            expr.keys, key_types, expected_key, "dict literal key")
        self._materialize_fresh_value_elements(
            expr.values, value_types, expected_value,
            "dict literal value")

        # Unify key types
        if is_union_or_optional_type(expected_key) or isinstance(expected_key, AnyType):
            key_type = expected_key
            for i, kt in enumerate(key_types, 1):
                if kt == expected_key:
                    continue
                try:
                    self.compat.check_type_compatible(
                        kt, expected_key, f"dict literal key {i}", expr.loc,
                        source_expr=expr.keys[i - 1],
                        target_is_storage_form=True,
                        boundary=boundary_of(expr, "keys", i - 1))
                except SemanticError:
                    exp_s, act_s = self.ctx.type_pair(expected_key, kt)
                    raise self.ctx.error(
                        f"Dict literal key {i} has type {act_s}, "
                        f"incompatible with annotated key type {exp_s}", expr)
        else:
            key_type = self._join_fixed_int_peers(
                expr.keys, key_types, expected_key, "dict literal key")
            if key_type is None:
                key_type = key_types[0]
            for i, kt in enumerate(key_types[1:], 2):
                verdict = join_inferred_value_types(
                    key_type, kt, self._unify_literal_types)
                if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
                    raise self.ctx.error(literal_mix_message(
                        verdict, "Dict has mixed key types", "key", i, kt,
                        key_type, expr.keys[:i], self._name_target_annotation(
                            expr, lambda f: f"dict[{f}, ...]")), expr)
                if verdict.joined is None:
                    raise self.ctx.error(
                        f"Dict has mixed key types: key {i} is {self._user_type_name(kt)}, "
                        f"but earlier keys are {self._user_type_name(key_type)}", expr,
                    )
                key_type = verdict.joined

        # Unify value types
        if (is_union_or_optional_type(expected_value)
                or isinstance(expected_value, AnyType)
                or (expected_value is not None and expected_value.needs_wrapper())
                or (expected_value is not None and any(
                    self.compat.is_covariant_generic_upcast(vt, expected_value)
                    for vt in value_types))):
            # Annotation provides a union/optional/Any/recursive-alias wrapper --
            # each value validates against the slot independently rather than
            # against its peers (heterogeneous values are the whole point of
            # these slot types; a recursive dict alias's values are leaves or
            # nested wrappers). Same when the annotated value is a covariant-
            # generic wrapper the values upcast to (Box[Dog] -> Box[Pet]):
            # check each against the annotation so the dict builds at the
            # annotated instantiation, not the peer-unified subclass.
            value_type = expected_value
            for i, vt in enumerate(value_types, 1):
                if vt == expected_value:
                    continue
                try:
                    self.compat.check_type_compatible(
                        vt, expected_value, f"dict literal value {i}", expr.loc,
                        source_expr=expr.values[i - 1],
                        target_is_storage_form=True,
                        boundary=boundary_of(expr, "values", i - 1))
                except SemanticError:
                    exp_s, act_s = self.ctx.type_pair(expected_value, vt)
                    raise self.ctx.error(
                        f"Dict literal value {i} has type {act_s}, "
                        f"incompatible with annotated value type {exp_s}", expr)
        else:
            value_type = self._join_fixed_int_peers(
                expr.values, value_types, expected_value,
                "dict literal value")
            if value_type is None:
                value_type = value_types[0]
            for i, vt in enumerate(value_types[1:], 2):
                # Literal-aware unification; the demotion hook converges jagged
                # pending-list values -- bare or wrapped in a tuple/dict -- to one
                # C++ type (see the array-literal peer-unify).
                verdict = join_inferred_value_types(
                    value_type, vt, self._unify_literal_types)
                if verdict.outcome is JoinOutcome.JOINED:
                    value_type = verdict.joined
                    continue
                if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
                    if self._hint_gave_float(verdict, expr.values[:i],
                                             value_slot):
                        value_type = (value_type if verdict.int_first
                                      else vt)
                        continue
                    raise self.ctx.error(literal_mix_message(
                        verdict, "Dict has mixed value types", "value", i,
                        vt, value_type, expr.values[:i],
                        self._name_target_annotation(
                            expr, lambda f:
                            f"dict[{python_type_name(key_type)}, {f}]")),
                        expr)
                raise self.ctx.error(
                    f"Dict has mixed value types: value {i} is {self._user_type_name(vt)}, "
                    f"but earlier values are {self._user_type_name(value_type)}", expr,
                )

        if expr.loc is not None:
            if not isinstance(expected_key, AnyType):
                for i, (k, kt) in enumerate(zip(expr.keys, key_types)):
                    self._warn_storage_element_copy(
                        k, kt, boundary_of(expr, "keys", i))
            if not isinstance(expected_value, AnyType):
                for i, (v, vt) in enumerate(zip(expr.values, value_types)):
                    self._warn_storage_element_copy(
                        v, vt, boundary_of(expr, "values", i))

        if self._probe_keeps_open(expr, (key_type, key_hint),
                                  (value_type, value_hint)):
            info = DictLiteralInfo(literal_id=self.literal_id_for(expr),
                                   expr=expr, key_type=key_type,
                                   value_type=value_type)
            self.keep_literal(info)
            return info.pending_type()

        # Resolve any literal types (bare or nested in tuples) using the
        # annotation as a structural hint.
        key_type = self._resolve_literals_with_hint(key_type, key_hint)
        value_type = self._resolve_literals_with_hint(value_type, value_hint)
        # Container elements must be owned -- views can't be stored in a dict.
        if isinstance(key_type, PendingViewType):
            key_type = key_type.family.owned_type
        if isinstance(value_type, PendingViewType):
            value_type = value_type.family.owned_type

        self.type_ops.validate_hashable_container_elem(key_type, "dict key", expr.loc)
        record_elements(self.ctx, expr, make_dict(key_type, value_type), row="B")
        return make_dict(key_type, value_type)

    def _analyze_set_literal(
        self, expr: TpySetLiteral,
        elem_hint: SlotHint | None = None,
    ) -> TpyType:
        """Analyze a set literal {value, ...}"""
        if not expr.elements:
            raise self.ctx.error(
                "Empty set literal requires type annotation "
                "(e.g. s: set[int] = set())", expr,
            )

        elem_types = [self._analyze_and_strip(e, elem_hint)
                      for e in expr.elements]
        expected_elem = _expected_of(elem_hint)
        # As for a dict literal: an element the hint would convert keeps
        # its own type.
        if self._converting_element(elem_types, elem_hint) is not None:
            elem_hint = expected_elem = None

        elem_types = [self.compat.stored_elem_type(e, t, expected_elem)
                      for e, t in zip(expr.elements, elem_types)]
        self._materialize_fresh_value_elements(
            expr.elements, elem_types, expected_elem,
            "set literal element")

        # Unify element types
        if (is_union_or_optional_type(expected_elem) or isinstance(expected_elem, AnyType)
                or (expected_elem is not None and any(
                    self.compat.is_covariant_generic_upcast(et, expected_elem)
                    for et in elem_types))):
            # Annotation provides a union/optional/Any -- each element validates
            # against the slot independently rather than against its peers. Same
            # for a covariant-generic element the values upcast to (parallel to
            # the dict-value path; moot for @nocopy Box/Rc, which are rejected
            # as set elements, but kept symmetric for a hashable covariant
            # value-type element).
            elem_type = expected_elem
            for i, et in enumerate(elem_types, 1):
                if et == expected_elem:
                    continue
                try:
                    self.compat.check_type_compatible(
                        et, expected_elem, f"set literal element {i}", expr.loc,
                        source_expr=expr.elements[i - 1],
                        target_is_storage_form=True,
                        boundary=boundary_of(expr, "elements", i - 1))
                except SemanticError:
                    exp_s, act_s = self.ctx.type_pair(expected_elem, et)
                    raise self.ctx.error(
                        f"Set literal element {i} has type {act_s}, "
                        f"incompatible with annotated element type {exp_s}", expr,
                    )
        else:
            elem_type = self._join_fixed_int_peers(
                expr.elements, elem_types, expected_elem,
                "set literal element")
            if elem_type is None:
                elem_type = elem_types[0]
            for i, et in enumerate(elem_types[1:], 2):
                verdict = join_inferred_value_types(
                    elem_type, et, self._unify_literal_types)
                if verdict.outcome is JoinOutcome.INT_FLOAT_MIX:
                    raise self.ctx.error(literal_mix_message(
                        verdict, "Set has mixed element types", "element", i,
                        et, elem_type, expr.elements[:i],
                        self._name_target_annotation(
                            expr, lambda f: f"set[{f}]")), expr)
                if verdict.joined is None:
                    raise self.ctx.error(
                        f"Set has mixed element types: element {i} is {self._user_type_name(et)}, "
                        f"but earlier elements are {self._user_type_name(elem_type)}", expr,
                    )
                elem_type = verdict.joined

        if expr.loc is not None and not isinstance(expected_elem, AnyType):
            for i, (elem, et) in enumerate(zip(expr.elements, elem_types)):
                self._warn_storage_element_copy(
                    elem, et, boundary_of(expr, "elements", i))

        if self._probe_keeps_open(expr, (elem_type, elem_hint)):
            info = SetLiteralInfo(literal_id=self.literal_id_for(expr),
                                  expr=expr, element_type=elem_type)
            self.keep_literal(info)
            return info.pending_type()

        elem_type = self._resolve_literals_with_hint(elem_type, elem_hint)
        # Container elements must be owned -- views can't be stored in a set.
        if isinstance(elem_type, PendingViewType):
            elem_type = elem_type.family.owned_type

        self.type_ops.validate_hashable_container_elem(elem_type, "set element", expr.loc)
        record_elements(self.ctx, expr, make_set(elem_type), row="B")
        return make_set(elem_type)

    def _analyze_list_repeat(self, expr: TpyListRepeat,
                             expected_elem: TpyType | None = None) -> TpyType:
        """Analyze a list repetition: [elements...] * count"""
        count_type = self.analyze_expr(expr.count)

        if not is_any_int_type(count_type):
            raise self.ctx.error(f"List repetition count must be an integer type, got {count_type}", expr)

        # Note: Empty list repetition [] * N is collapsed to [] in the parser

        # Analyze all elements
        elem_types = [self.compat.stored_elem_type(
            e, unwrap_own(self.analyze_expr(e)), expected_elem)
            for e in expr.elements]
        first_type = elem_types[0]

        # Check all elements are compatible (similar to array literal)
        for i, elem_type in enumerate(elem_types[1:], 2):
            if isinstance(first_type, IntLiteralType) and isinstance(elem_type, IntLiteralType):
                continue
            if isinstance(elem_type, IntLiteralType) and is_integer_type(first_type):
                continue
            if isinstance(first_type, IntLiteralType) and is_integer_type(elem_type):
                first_type = elem_type
                continue
            if isinstance(first_type, FloatLiteralType) and isinstance(elem_type, FloatLiteralType):
                continue
            if isinstance(elem_type, FloatLiteralType) and is_float_type(first_type):
                continue
            if isinstance(first_type, FloatLiteralType) and is_float_type(elem_type):
                first_type = elem_type
                continue
            if first_type != elem_type:
                exp_s, act_s = self.ctx.type_pair(first_type, elem_type)
                raise self.ctx.error(f"List repetition element {i} has type {act_s}, expected {exp_s}", expr)

        # Repetition copies the element into every slot (CPython aliases),
        # so a C++-copy-deleted element (@nocopy or __del__, directly or via
        # fields/parents; __copy__ restores copyability) cannot back any
        # repeat container; reject with guidance before C++ template errors.
        for elem_type in elem_types:
            if self.ctx.is_type_non_copyable(elem_type):
                raise self.ctx.error(
                    f"Cannot repeat an element of non-copyable type "
                    f"{elem_type}: repetition copies the element into every "
                    f"slot. Construct each slot instead, e.g. "
                    f"[... for _ in range(n)]",
                    expr)
        # Each element is a list literal's element, the same owning sink.
        if expr.loc is not None:
            for i, (elem, et) in enumerate(zip(expr.elements, elem_types)):
                self._warn_storage_element_copy(
                    elem, et, boundary_of(expr, "elements", i))
                if self.ctx.slot_step_commits():
                    self.compat.register_repeated_copy(
                        elem, unwrap_ref_type(unwrap_own(et)))

        # Global context -> ListType (no deferred resolution); a container
        # owns its elements, as the pending list below does by construction.
        if self.ctx.func.current_function is None:
            return make_list(owned_element_type(first_type))

        # Function-local context -> PendingListType for deferred resolution
        # Compute size if count is compile-time constant
        if isinstance(expr.count, TpyIntLiteral):
            size = len(expr.elements) * expr.count.value
        else:
            size = -1  # Variable count -- cannot resolve to Array

        literal_id = self.literal_id_for(expr)

        info = ListLiteralInfo(
            literal_id=literal_id,
            expr=expr,
            element_type=first_type,
            size=size,
            is_global=self.ctx.is_top_level,
        )
        self.keep_literal(info)

        return PendingListType(first_type, size, literal_id)

    def _analyze_list_comprehension(
        self, expr: TpyListComprehension, expected_elem: SlotHint | None = None
    ) -> TpyType:
        return self._analyze_elem_comprehension(expr, expected_elem, kind="list")

    def _analyze_set_comprehension(
        self, expr: TpySetComprehension, expected_elem: SlotHint | None = None
    ) -> TpyType:
        return self._analyze_elem_comprehension(expr, expected_elem, kind="set")

    def _analyze_generator_expression(self, expr: TpyGeneratorExpression) -> TpyType:
        self._check_comp_clause_names(expr)
        elem_type = self._resolve_comp_iterable(expr.generators[0], expr)
        # Stamped where the comprehensions stamp it: lowering reads the fact
        # off the head (an `Iterator[Own[T]]` source has no genexpr lowering
        # yet).
        self._stamp_comp_source_facts(expr, 0, elem_type)
        # The generator is a function of its own, analyzed once: its body
        # meets its own slots, never a probe's.
        with self.ctx.probe_slot_scope(False):
            return self._analyze_genexpr_function(expr, elem_type)

    def _check_comp_clause_names(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension | TpyGeneratorExpression,
    ) -> None:
        """Reject the name reuse across `for` clauses that CPython either
        resolves surprisingly or fails on at run time.

        All clauses share one scope, so a name two clauses bind is one
        variable rebound by the inner loop. And a name a LATER clause binds is
        already that clause's variable in an earlier clause's filter or inner
        iterable, where CPython raises UnboundLocalError -- except in clause
        0's iterable, which runs in the enclosing scope and reads the
        enclosing name. `_` is the conventional throwaway target, so binding
        it in several clauses stays legal while nothing in the comprehension
        reads it back."""
        gens = expr.generators
        if len(gens) < 2:
            return
        reads_underscore = any("_" in collect_name_refs(e, into_lambdas=True)
                               for e in expr.children()
                               if e is not gens[0].iterable)
        bound_by: dict[str, int] = {}
        for k, gen in enumerate(gens):
            for name in gen.targets:
                # `x, x` in one clause binds one variable twice, as CPython.
                if (bound_by.get(name, k) != k
                        and (name != "_" or reads_underscore)):
                    raise self.ctx.error(
                        f"'{name}' is bound by two `for` clauses of this "
                        f"comprehension; rename one", gen.iterable)
                bound_by.setdefault(name, k)
        for k, gen in enumerate(gens):
            # The iterable runs before this clause binds; its filters after.
            reads = [(e, k) for e in gen.conditions]
            if k > 0:
                reads.insert(0, (gen.iterable, k - 1))
            for e, last_bound in reads:
                for name in sorted(collect_name_refs(e, into_lambdas=True)):
                    j = bound_by.get(name)
                    if j is not None and j > last_bound:
                        raise self.ctx.error(
                            f"'{name}' is read before the `for` clause that "
                            f"binds it", e)

    def _head_step_view(self, family: ViewTypeFamily, name: str,
                        line: 'int | None') -> TpyType:
        """A comprehension head target's view of the step, as a for head's
        (`step_view`): it lends no view to a local, and is never live
        across a suspension."""
        deduction = self.compat.deduction
        view = deduction.step_view(family, name, line, frame_unsafe=False)
        pending = pending_view_of(view)
        assert pending is not None
        deduction.mark_view_non_lending(family, pending.var_id)
        return view

    def _stamp_comp_source_facts(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension | TpyGeneratorExpression,
        k: int, elem_type: TpyType,
    ) -> None:
        """Stamp clause `k`'s source facts before its body: what each step
        hands over (`step_handover_paths`, as a `for` stamps it). Only the
        innermost clause's element can be handed to the sink; an outer
        clause's owned element stays in its iterator's step slot while the
        inner clauses borrow it."""
        gen = expr.generators[k]
        self.ctx.comp_candidates.pop(gen, None)
        self._set_comp_consumption(
            gen, self._comp_consuming_iter(expr, gen, elem_type), elem_type)
        if (gen.step_handover and isinstance(expr, TpyGeneratorExpression)
                and len(expr.generators) > 1):
            # No generator-expression frame takes over its source's elements;
            # the single-clause form keeps its lowering refusal.
            raise self.ctx.error(
                "a generator expression cannot iterate a source that yields "
                "owned values; use a list comprehension or a `for` loop",
                gen.iterable)

    def _set_comp_consumption(self, gen: TpyComprehensionGenerator,
                              fi: 'FunctionInfo | None',
                              step: TpyType) -> None:
        """Stamp clause `gen`'s consumption: given up to its consuming
        `__iter__` (`fi`), every step it yields (of type `step`) is the
        clause's own; else it hands over what its source's steps do
        (`step_handover_paths`)."""
        gen.consuming_iter_fi = fi
        gen.step_handover = (
            leaf_paths(unwrap_own(unwrap_ref_type(step))) if fi is not None
            else step_handover_paths(self.ctx, gen.iterable,
                                     unwrap_ref_type(step)))

    def _comp_consuming_iter(self, expr: TpyExpr,
                             gen: TpyComprehensionGenerator,
                             elem_type: TpyType) -> 'FunctionInfo | None':
        """The consuming `__iter__` a comprehension clause gives its source
        up to before its body, by the consumption rule a `for` takes
        (`consuming_iteration`): a source whose type is iterated only by
        consuming it. The innermost clause of any other source waits for
        its element (`CompCandidate`, `_settle_comp_consumption`), as a
        `for` waits for its body: only its variable reaches a sink. A
        generator expression's frame takes over no source: it lends
        (`lent_iteration`)."""
        t = self.ctx.get_expr_type(gen.iterable)
        if not isinstance(t, TpyType):
            return None
        t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(unwrap_own(t))))
        if isinstance(expr, TpyGeneratorExpression):
            self.compat.lent_iteration(t, gen.iterable)
            return None
        if not consuming_only(t, self.ctx.registry):
            if (gen is expr.generators[-1] and gen.head is None
                    and gen.unpack_vars is None):
                self.ctx.comp_candidates[gen] = CompCandidate(elem_type)
            return None
        return self.compat.consuming_iteration(
            gen.iterable, t, gen,
            lambda: self._set_comp_consumption(gen, None, elem_type),
            moved_out=False, elem_type=elem_type).fi

    def _settle_comp_consumption(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        sinks: 'list[tuple[TpyExpr, bool]]',
    ) -> list[bool]:
        """Decide each sink's move and a waiting clause's consumption
        (`CompCandidate`) once its element(s) are analyzed and its scope
        left, as a `for` decides after its body (`consuming_iteration`): it
        moves its variable out where a read holds it -- an owning slot
        inside the sinks, or a sink (`sinks`: each with whether it is the
        last-evaluated one) that is the variable itself (`comp_elem_moves`).
        Consumed, the reads it held make their moves; lent -- now, or once
        the body settles its source's ownership (the revert) -- the clause
        takes the one lending path (`lend`), whose copies the reads'
        records declare. Returns whether each sink moves, as decided now."""
        gen = expr.generators[-1]
        verdicts = [self.compat.comp_elem_moves(gen, e, is_last_sink=last)
                    for e, last in sinks]
        cand = self.ctx.comp_candidates.get(gen)
        if cand is None:
            return verdicts
        del self.ctx.comp_candidates[gen]
        t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(unwrap_own(
            self.ctx.get_expr_type(gen.iterable)))))
        finish = cand.finish

        def lend() -> None:
            self._set_comp_consumption(gen, None, cand.step)
            for read, _move in cand.moves:
                self.ctx.comp_moves.pop(read, None)
            if finish is not None:
                finish.decide_copies()

        fi = self.compat.consuming_iteration(
            gen.iterable, t, gen, lend, moved_out=bool(cand.moves),
            elem_type=cand.step).fi
        if fi is not None:
            self._set_comp_consumption(gen, fi, cand.step)
            for read, move in cand.moves:
                self.ctx.comp_moves[read] = move
        else:
            held = [read for read, _move in cand.moves]
            verdicts = [v and not any(peel_coerce(e) is r for r in held)
                        for v, (e, _last) in zip(verdicts, sinks)]
        if finish is not None:
            finish()
        return verdicts

    def _analyze_genexpr_function(self, expr: TpyGeneratorExpression,
                                  elem_type: TpyType) -> TpyType:
        """A genexpr is a generator function created where it is written.

        Its source is the first param, already analyzed above in this
        function's flow (it is evaluated at creation); every enclosing local
        the element and filters read is a further param, taken by reference.
        The body is analyzed once, as a function, so every per-function fact
        the frame emitter reads comes from the ordinary lifecycle."""
        gens = expr.generators
        gen = gens[0]
        outer = self.ctx.func.current_function
        loc = expr.loc
        # The function's own names (source, range bounds, unpack holders) must
        # not shadow a name the body reads from the enclosing function.
        body_names = collect_name_refs(expr.element_expr)
        for k, g in enumerate(gens):
            if k > 0:
                body_names |= collect_name_refs(g.iterable)
            for cond in g.conditions:
                body_names |= collect_name_refs(cond)
        targets = {n for g in gens for n in g.targets}
        written, written_globals = self._genexpr_written_names(expr)
        # Its body is analyzed under a function state of its own; its loop
        # variables only shadow an enclosing name.
        self.pend.settle_names(
            body_names - targets - set(written) - written_globals, expr,
            "read by a generator expression")
        self.pend.settle_names(
            set(written) | written_globals, expr,
            "written by a generator expression")
        body_names |= targets | set(written)

        def fresh(base: str) -> str:
            # A frame's constructor spells a param `<name>_`, so a name one
            # underscore away from a body name collides there too.
            name, n = base, 0
            while any(name in (other, other + "_") or name + "_" == other
                      for other in body_names):
                n += 1
                name = f"{base}{n}"
            body_names.add(name)
            return name

        def clause_loop(g: TpyComprehensionGenerator, source: TpyExpr,
                        body: list[TpyStmt], at: 'SourceLocation | None') -> TpyForEach:
            if g.unpack_vars is None:
                return TpyForEach(g.var, source, body, loc=at, comp_clause=g)
            synth = fresh("__for_tup_gx")
            unpack = TpyTupleUnpack(targets=list(g.unpack_vars),
                                    value=TpyName(synth, loc=at), loc=at)
            return TpyForEach(synth, source, [unpack] + body, loc=at,
                              is_tuple_unpack=True, comp_clause=g)

        # One nested loop per clause, each clause's filters guarding what
        # runs inside it, the yield innermost. Only clause 0's source is the
        # frame's param; an inner clause's source is evaluated in the body,
        # once per outer element that passed the outer filters.
        inner: list[TpyStmt] = [TpyYield(expr.element_expr, loc=expr.element_expr.loc or loc)]
        for k in range(len(gens) - 1, -1, -1):
            for cond in reversed(gens[k].conditions):
                inner = [TpyIf(cond, inner, [], loc=cond.loc or loc)]
            if k > 0:
                inner = [clause_loop(gens[k], gens[k].iterable, inner,
                                     gens[k].iterable.loc or loc)]
        # A `range(...)` source: its bounds are evaluated here, where the
        # genexpr is written, and handed over by value; the body loops over a
        # range of them, which the frame walks with plain counters instead of
        # an iterator over a Range object.
        range_args: list[TpyExpr] = []
        it = gen.iterable
        if (self.ctx.calls_builtin(it, "range") and not it.kwargs
                and 1 <= len(it.args) <= 3
                and not any(isinstance(a, TpyStarUnpack) for a in it.args)):
            range_args = list(it.args)
        src_name = fresh("__src")
        bound_names = [fresh(f"__r{i}") for i in range(len(range_args))]
        src: TpyExpr = TpyName(src_name, loc=loc)
        if range_args:
            # The builtin the source call resolved to, never a name the
            # frame resolves again: its loop variable or a bound may shadow
            # the source's spelling.
            src = TpyCall(self.ctx.builtin_callee("range", loc),
                          [TpyName(n, loc=loc) for n in bound_names], loc=loc)
        loop = clause_loop(gen, src, inner, loc)
        self.ctx.genexpr_counter += 1
        if not self.ctx.in_function_body():
            outer = None    # module level
        owner = outer.name if outer is not None else "module"
        # A loop var binds a copy of a value element, so a `readonly` on one
        # (a view of a readonly dict) says nothing about it -- the for
        # statement peels it the same way.
        src_elem = canonical_readonly(
            resolve_int_literals(elem_type, self.ctx.default_int_for_literal))
        src_type: TpyType = make_iterable(src_elem)
        # A borrowed container keeps its own type: the frame walks it by
        # begin/end, and a reference element (or a tuple member) aliases the
        # source instead of riding a copied step result.
        it_type = self.ctx.get_expr_type(gen.iterable)
        container_lvalue = (
            is_stable_address_lvalue(gen.iterable) and it_type is not None
            and not is_protocol_type(unwrap_readonly(unwrap_ref_type(it_type)))
            and builtin_modules.is_native_iterable(
                unwrap_readonly(unwrap_ref_type(it_type)),
                registry=self.ctx.registry))
        # A nested def cannot hand an unsettled literal type of ITS enclosing
        # function any further up, so there the deduced source slot stands in
        # for the container's own type.
        by_protocol = (container_lvalue and self.ctx.func.in_nested_def
                       and contains_pending_leaf(it_type))
        # The ELEMENT has no stand-in: the loop var is a frame field and needs
        # its type when the nested def ends, before the literal settles
        # (BUGS.md#genexpr-nested-def-literal-record-unpack).
        if self.ctx.func.in_nested_def and _has_pending_literal_below(
                elem_type, self.ctx.func.nested_def_first_literal):
            raise self.ctx.error(
                "a generator expression in a nested function cannot iterate a "
                "container whose elements are container literals of the "
                "enclosing function with no declared type; annotate the "
                "container where it is created", gen.iterable)
        if container_lvalue and not by_protocol:
            src_type = unwrap_ref_type(it_type)
        source_params: list[tuple[str, TpyType]] = [(src_name, src_type)]
        if range_args:
            source_params = [
                (n, resolve_int_literals(
                    unwrap_ref_type(self.ctx.get_expr_type(a) or elem_type),
                    self.ctx.default_int_for_literal))
                for n, a in zip(bound_names, range_args)]
        func = TpyFunction(
            name=f"{GENEXPR_FUNC_PREFIX}{owner}_{self.ctx.genexpr_counter}",
            params=source_params, return_type=None, body=[loop],
            is_genexpr=True, loc=loc)
        func.genexpr_container_by_protocol = by_protocol
        func.genexpr_owner = owner if outer is not None else None
        sources = range_args if range_args else [gen.iterable]
        func.genexpr_source_spans = {name: src_expr.loc for (name, _), src_expr in zip(source_params, sources)
                                     if src_expr.loc is not None}
        func.genexpr_step_handover = gen.step_handover
        self.ctx.genexpr_roots[func] = self.ctx.func.body_root
        # The frame is generic over every type parameter visible where it is
        # written: the class's, the function's, and those of each generic a
        # nested def is written in.
        ns = self.ctx.func.current_ns
        carriers = [lv.type_params_of
                    for lv in (ns.type_param_levels() if ns else ())][::-1]
        carried = visible_type_params(*carriers) or {}
        func.type_params = list(carried)
        func.type_param_kinds = list(carried.values())
        func.type_param_bounds = {
            name: bound for d in carriers
            for name, bound in (d.type_param_bounds or {}).items()}
        # Inside a nested def the names it captured from ITS enclosing function
        # are capturable too: the frame takes a reference either way.
        assigned = (self.ctx.func.definitely_assigned
                    | (self.ctx.func.outer_scope_locals or set()))
        free_names = _nested_def_free_names(
            func, self.ctx.local_names_for(func))
        # The written names are captured like the read ones -- the frame holds
        # the enclosing variable by reference -- and are rebound by every pull.
        captures = sorted({n for n in free_names
                           if n in assigned and n not in written_globals}
                          | set(written))
        reads = tuple(TpyName(name, loc=loc) for name in captures)
        narrowed: list[str] = []
        rebindable = [n for n in captures
                      if n in written or self._capture_may_be_rebound(n)]
        for read in reads:
            declared = (self.ctx.func.current_scope.bound_type(read.name)
                        if self.ctx.func.current_scope is not None else None)
            if read.name in written:
                # The body stores into the enclosing variable, so it holds the
                # variable's own type, never the narrowing proved here -- and
                # creating the frame reads no value of it.
                captured = unwrap_own(unwrap_ref_type(declared))
                self.ctx.set_expr_type(read, captured)
                func.params.append((read.name, captured))
                continue
            # A capture borrows the enclosing variable whatever that variable
            # owns, so the param never takes its `Own`.
            captured = unwrap_own(self.analyze_expr(read))
            bare = (unwrap_readonly(unwrap_ref_type(declared))
                    if declared is not None else None)
            is_narrowed = (isinstance(bare, (OptionalType, UnionType))
                           and captured != bare)
            if is_narrowed and read.name not in rebindable:
                narrowed.append(read.name)
            if is_narrowed and read.name in rebindable:
                # The body runs at each PULL, and something between two pulls
                # can rebind this name: the narrowing proved at creation does
                # not hold there, so the body sees the declared type and
                # checks its own reads.
                if not isinstance(bare, OptionalType):
                    raise self.ctx.error(
                        f"'{read.name}' is narrowed here, but the loop this "
                        f"generator expression feeds rebinds it between pulls; "
                        f"bind the narrowed value to a local first", read)
                captured = unwrap_ref_type(declared)
                self.ctx.set_expr_type(read, captured)
            func.params.append((read.name, captured))
        func.capture_params = tuple(captures)
        func.genexpr_nonlocals = tuple(written)
        func.genexpr_globals = tuple(sorted(written_globals))
        root = self.ctx.func.body_root
        if root is not None and outer is not None:
            # A capture bound by a comprehension or lambda around the
            # expression reads that binding, not the creator's.
            scope = self.ctx.func.current_scope
            self.ctx.genexpr_creators.setdefault(root, []).append(
                GenexprCreation(func, outer, scope.body_reads(captures)
                                if scope is not None else tuple(captures)))
        # The frame iterates the source through its own param while the body
        # may name the same container itself -- a capture, or a module global
        # it reads directly; the loop's loan on the param alone would not see
        # a growth through that name. A name free in the body resolves there
        # to the same storage it does here.
        source_storage = (None if range_args
                          else iterated_storage(self.ctx, gen.iterable))
        source_loans = () if source_storage is None else tuple(
            (key, loan) for key, loan in source_storage.loans
            if key.root in free_names)
        # The frame's own loop files the loan on its param; whether the
        # source has a loan key at all is decided here, as a comprehension
        # clause's is.
        gen.iter_borrow_unplaceable = (source_storage is not None
                                       and source_storage.unplaceable)
        assert self.ctx.analyze_genexpr_function is not None
        # An earlier analysis of this node built a function of its own (an
        # overload trial's, a lambda's at other parameter types): this one
        # replaces it.
        self.ctx.analyze_genexpr_function(
            func, source_loans,
            enclosing_scope_facts(
                self.ctx, set(written),
                lambda name: bool(self.stmts._stmt_stack)
                and self.stmts._declaration_in_scope(
                    name, self.stmts._stmt_stack[-1])),
            self._genexpr_scope_owner(), expr.frame_func, tuple(carriers))
        # The frame's stores reach the enclosing variables from its creation
        # on: a consumer in this statement pulls it here.
        for name in written + sorted(written_globals):
            self.narrowing.forget(name)
        assert func.generator_yield_type is not None
        reject_rebound_iterated_capture(
            self.ctx, expr, func, rebindable,
            "the loop it feeds rebinds it between pulls")
        # Creating the frame hands the source and the captures to the function
        # the way a call hands over its arguments, so its mutation facts reach
        # this function the same way: a body that mutates through its loop var
        # or a capture keeps the enclosing param a mutable borrow, and one that
        # may grow or rewrite a capture conflicts with the loans held on it here
        # and demotes the views borrowed out of it.
        frame_fi = body_function_info(self.ctx.registry, func)
        if frame_fi is not None:
            creation = TpyCall(TpyName(func.name, loc=loc),
                               (range_args or [gen.iterable]) + list(reads), loc=loc)
            creation.resolved_function_info = frame_fi
            # The frame reads a capture afresh at each pull, so a capture is
            # held whole -- unless the yield may point into it (`ys[i][1:]`
            # views an element of `ys`), or an inner `for` clause iterates it
            # across pulls the way the frame iterates its source.
            lent = ({r.name for lo in lent_operands(
                         expr.element_expr, func.generator_yield_type,
                         expr_type=None)
                     for r in lend_places(self.ctx, lo.expr)}
                    if frame_yield_may_borrow(func.generator_yield_type)
                    else set())
            n_source = len(range_args) or 1
            iterated = genexpr_iterated_roots(func)
            frame_fi.root.held_whole_params = frozenset(
                n_source + k for k, name in enumerate(captures)
                if name not in lent and name not in iterated)
            self.calls.commit_facts(creation, None)
            expr.frame_creation = creation
        expr.frame_func = func
        expr.frame_captures = reads
        expr.frame_rebindable = tuple(rebindable)
        self.ctx.stmt_genexprs.append((expr, tuple(narrowed)))
        expr.frame_range_args = tuple(range_args)
        expr.result_elem_type = func.generator_yield_type
        return GenExprType(func.generator_yield_type)

    def _genexpr_written_names(
            self, expr: TpyGeneratorExpression
    ) -> tuple[list[str], set[str]]:
        """The enclosing variables this generator expression's frame writes:
        the targets of the walruses PEP 572 binds in the enclosing scope S
        (`walrus_used_outside`), its own and those of the generator
        expressions nested in its body, whose frames reach S through this
        one. Each is an implicit `nonlocal` of the frame (S a function), or
        an implicit `global` (S the module, or S declares it `global`):
        returned as (nonlocal names, global names). Each must be bound
        before the expression: a target S has not bound yet is a variable
        that may not be assigned where the frame takes it."""
        carried: dict[str, TpyNamedExpr] = {}
        first_source = expr.generators[0].iterable

        def visit(node: TpyExpr) -> bool:
            if node is first_source:
                return False
            if isinstance(node, TpyGeneratorExpression):
                for w in node.walrus_used_outside:
                    carried.setdefault(w.target, w)
            return True

        walk_expr_tree(expr, visit)
        if not carried:
            return [], set()
        if self._in_lambda_body():
            # A lambda is S, and the frame cannot reach a lambda's local.
            walrus = next(iter(carried.values()))
            raise self.ctx.error(
                f"assignment expression in a generator expression cannot "
                f"yet bind '{walrus.target}' in the enclosing scope; use a "
                f"for loop or a list comprehension", walrus)
        fs = self.ctx.func
        module_scope = not self.ctx.in_function_body()
        written: list[str] = []
        written_globals: set[str] = set()
        for name, walrus in carried.items():
            # A module variable bound only inside a block (`if`, `try`,
            # `with`) is a local of the module's init body, not a slot.
            is_global = (name in fs.global_declarations
                         or (module_scope and self.ctx.global_scope.lookup(
                             name) is not None))
            if name in fs.global_declarations:
                bound = self.ctx.global_scope.lookup(name) is not None
            else:
                # A nested def's `nonlocal` is the enclosing function's
                # variable, declared there whether or not it is assigned.
                bound = (name in fs.definitely_assigned
                         or name in fs.current_nonlocal_names)
            if not bound:
                # The frame holds S's variable from its creation on, and
                # may never run: S has to bind it first.
                raise self.ctx.error(not_assigned_message(name), walrus)
            if is_global:
                written_globals.add(name)
            else:
                written.append(name)
        return written, written_globals

    def _walrus_binds_outside(self, name: str) -> bool:
        """Whether a walrus of `name` here binds a variable of a scope around
        the body being analyzed: inside a comprehension, or a target a
        generator expression's frame writes for its enclosing scope."""
        if self.ctx.in_comprehension:
            return True
        here = self.ctx.func.current_function
        return (isinstance(here, TpyFunction) and here.is_genexpr
                and (name in here.genexpr_nonlocals
                     or name in here.genexpr_globals))

    def _in_lambda_body(self) -> bool:
        """Whether the code being analyzed is a lambda's body (of this
        function, not of one around a generator expression it sits in)."""
        scope = self.ctx.func.current_scope
        while scope is not None and scope is not self.ctx.global_scope:
            if scope.lambda_node is not None:
                return True
            if scope.function_root:
                return False
            scope = scope.parent
        return False

    def _genexpr_scope_owner(self) -> 'TpyFunction | None':
        """The function a generator expression created here is written in:
        the one around an enclosing generator expression's frame, whose
        variables a store from the frame reaches; None at module level."""
        here = self.ctx.func.current_function
        if isinstance(here, TpyFunction) and here.is_genexpr:
            return self.ctx.enclosing_function()
        return here if self.ctx.in_function_body() else None

    def _capture_may_be_rebound(self, name: str) -> bool:
        """Whether something that runs between two pulls of a genexpr created
        here can rebind `name`: the body of a `for` it feeds, or a closure
        that writes the name. An argument-position consumer (`sum`, `any`,
        `list`) pulls to the end inside one expression, so nothing can."""
        if name in self.ctx.func.closure_written_names:
            return True
        return any(name in _rebound_in(body) for body in self.ctx.for_head_bodies)

    def _track_pending_elem_field(self, node: object, attr: str, typ: TpyType) -> None:
        """Record a comprehension element/key/value-type snapshot for finalization.

        The snapshot is taken before the deferred resolver runs; if it holds a
        Pending* container type (a list-literal element), the resolver only
        updates the element node, leaving this cached copy stale and crashing
        codegen's to_cpp(). resolve_all replays these to read the resolved type.
        """
        if contains_pending_leaf(typ):
            self.ctx.func.pending_elem_type_fields.append((node, attr))

    def _analyze_elem_comprehension(
        self, expr: TpyListComprehension | TpySetComprehension,
        expected: SlotHint | None,
        kind: Literal["list", "set"],
    ) -> TpyType:
        """Shared analysis for list and set comprehensions. Its slot step
        (`reenter`) runs only the element's: the clauses, their scope and
        their loans are its body."""
        if self._stepping is expr:
            result_elem_type = self._step_comp_elements(expr, expected)
            moves, = self._settle_comp_consumption(
                expr, [(expr.element_expr, True)])
        else:
            self._check_comp_clause_names(expr)
            elem_type = self._resolve_comp_iterable(expr.generators[0], expr)
            # An Own[T]-yielding source (e.g. a generator) hands ownership to
            # the comprehension: a last-use bare-loop-var element is MOVED
            # into the result (codegen mirrors the consuming for-append), not
            # copied.
            self._stamp_comp_source_facts(expr, 0, elem_type)

            if self.scopes is None:
                raise RuntimeError(f"{kind} comprehension requires ScopeTracker")
            result_elem_type = self._enter_comp_scope(expr, elem_type, expected)
            moves, = self._settle_comp_consumption(
                expr, [(expr.element_expr, True)])
        expected_elem = _expected_of(expected)
        if self._converting_element([result_elem_type], expected) is not None:
            expected_elem = None
        result_elem_type = self.compat.stored_elem_type(
            expr.element_expr, result_elem_type, expected_elem)

        if isinstance(result_elem_type, IntLiteralType) and expected_elem is None:
            # A literal-valued element widens past the default int as a
            # literal-seeded local does; at an annotated element it stays
            # literal so the coercion below range-checks it.
            result_elem_type = self.ctx.default_int_for_literal(
                result_elem_type, expr.element_expr)
        if isinstance(result_elem_type, FloatLiteralType):
            result_elem_type = expected_elem if is_float_type(expected_elem) else FLOAT

        # Placed after the comp scope exits so the loop var is no longer in
        # `loop_vars`. One owned-sink check for every element: it registers
        # the copy, and the read's record drops it where the clause moves the
        # variable out (`moves`, settled above) -- a clause the settled body
        # turns back to lending keeps it.
        if moves or (expr.element_expr.loc is not None
                     and not isinstance(expected_elem, AnyType)):
            self._warn_storage_element_copy(expr.element_expr,
                                            result_elem_type,
                                            boundary_of(expr, "element_expr"))

        if expected_elem is not None and result_elem_type != expected_elem:
            # Subclass coercion excluded: storing Child in list/set[Base] silently
            # slices objects (same invariance as container literals). Covariant-
            # generic wrapper upcasts (Box[Dog] -> Box[Pet]) are exempt -- a
            # representation-preserving converting move, not slicing -- and flow
            # through coerce_expr below.
            if (isinstance(result_elem_type, NominalType) and result_elem_type.is_user_record
                    and isinstance(expected_elem, NominalType) and expected_elem.is_user_record
                    and not self.compat.is_covariant_generic_upcast(result_elem_type, expected_elem)):
                exp_s, act_s = self.ctx.type_pair(expected_elem, result_elem_type)
                raise self.ctx.error(
                    f"{kind.capitalize()} comprehension element has type {act_s}, "
                    f"incompatible with annotated element type {exp_s}", expr
                )
            expr.element_expr = self.compat.coerce_expr(
                expr.element_expr, result_elem_type, expected_elem,
                f"{kind} comprehension element", coercion_ctx=CoercionContext.INIT,
                target_is_storage_form=True,
                boundary=boundary_of(expr, "element_expr"))
            result_elem_type = expected_elem

        if kind == "set":
            self.type_ops.validate_hashable_container_elem(result_elem_type, "set element", expr.loc)

        # Container elements are stored owned, so the slot drops the source's
        # Own / Ref markers: Own[DynProtocol] would render `unique_ptr<P>`
        # against a bare `P` slot, a borrow-returning call's Ref[P] a vector
        # of references, and a tuple's per-element markers reference members
        # (the comprehension would alias where the equivalent literal copies).
        result_elem_type = owned_element_type(result_elem_type)
        expr.result_elem_type = result_elem_type
        self._track_pending_elem_field(expr, "result_elem_type", result_elem_type)

        if kind == "list":
            array_size = self._try_comp_array_size(expr)
            if array_size is not None and self.ctx.func.current_function is not None:
                literal_id = self.literal_id_for(expr)
                info = ListLiteralInfo(
                    literal_id=literal_id,
                    expr=expr,
                    element_type=result_elem_type,
                    size=array_size,
                    is_global=self.ctx.is_top_level,
                )
                self.keep_literal(info)
                return PendingListType(result_elem_type, array_size, literal_id)

        return make_set(result_elem_type) if kind == "set" else make_list(result_elem_type)

    def _try_comp_array_size(self, expr: TpyListComprehension) -> int | None:
        """Return the compile-time known size if this comprehension can be an Array."""
        if len(expr.generators) > 1:
            return None
        gen = expr.generators[0]
        if gen.conditions:
            return None

        # The Array build evaluates the element expression inside the
        # array_from_index lambda; an @error_return call's unwrap emits a
        # function-targeting `return`/`goto` (codegen's
        # _maybe_error_return_unwrap) that would mistarget from a lambda
        # body, so such elements stay on the inline vector path.
        if _expr_has_error_return_call(expr.element_expr):
            return None

        # range(N) or range(start, stop) with literal args
        if self.ctx.calls_builtin(gen.iterable, "range"):
            size = self._range_literal_size(gen.iterable)
        else:
            # Array[T, N] source -- size is known from the type
            iterable_type = unwrap_readonly(self.ctx.get_expr_type(gen.iterable))
            size = iterable_type.type_args[1] if is_array(iterable_type) else None

        # array_from_index expands an N-element braced-init-list at C++
        # template-instantiation time; cap N so a huge literal range doesn't
        # become a compile-time / object-size cliff (the vector path is O(1)
        # emitted code regardless of N).
        if size is not None and size > _COMP_ARRAY_MAX_SIZE:
            return None
        return size

    @staticmethod
    def _try_int_literal(expr: TpyExpr) -> int | None:
        """Extract an integer literal value, unwrapping TpyCoerce and unary minus."""
        return const_tuple_index(expr.expr if isinstance(expr, TpyCoerce) else expr)

    def _range_literal_size(self, call: TpyCall) -> int | None:
        """Extract compile-time size from range() with literal args."""
        args = call.args
        if len(args) == 1:
            n = self._try_int_literal(args[0])
            if n is not None:
                return max(n, 0)
        elif len(args) == 2:
            s = self._try_int_literal(args[0])
            e = self._try_int_literal(args[1])
            if s is not None and e is not None and e >= s:
                return e - s
        elif len(args) == 3:
            s = self._try_int_literal(args[0])
            e = self._try_int_literal(args[1])
            d = self._try_int_literal(args[2])
            if s is not None and e is not None and d is not None and d != 0:
                if d > 0 and e > s:
                    return (e - s + d - 1) // d
                elif d < 0 and s > e:
                    return (s - e - d - 1) // (-d)
                else:
                    return 0
        return None

    def _analyze_dict_comprehension(
        self, expr: TpyDictComprehension,
        key_hint: SlotHint | None = None,
        value_hint: SlotHint | None = None,
    ) -> TpyType:
        """Analyze a dict comprehension: {key: value for var in iterable if
        cond}. Its slot step runs only the key's and value's (as a list
        comprehension's)."""
        sinks = [(expr.key_expr, False), (expr.value_expr, True)]
        if self._stepping is expr:
            key_type, value_type = self._step_comp_elements(
                expr, (key_hint, value_hint))
            key_moves, value_moves = self._settle_comp_consumption(
                expr, sinks)
        else:
            self._check_comp_clause_names(expr)
            elem_type = self._resolve_comp_iterable(expr.generators[0], expr)
            self._stamp_comp_source_facts(expr, 0, elem_type)

            if self.scopes is None:
                raise RuntimeError("dict comprehension requires ScopeTracker")
            key_type, value_type = self._enter_comp_scope(
                expr, elem_type, (key_hint, value_hint))
            key_moves, value_moves = self._settle_comp_consumption(
                expr, sinks)
        expected_key = _expected_of(key_hint)
        expected_value = _expected_of(value_hint)
        if self._converting_element([key_type], key_hint) is not None:
            expected_key = None
        if self._converting_element([value_type], value_hint) is not None:
            expected_value = None

        key_type = self.compat.stored_elem_type(expr.key_expr, key_type,
                                                expected_key)
        value_type = self.compat.stored_elem_type(expr.value_expr,
                                                  value_type, expected_value)
        # As the list/set element: an annotated key / value stays literal for
        # the range-checking coercion below.
        if isinstance(key_type, IntLiteralType) and expected_key is None:
            key_type = self.ctx.default_int_for_literal(key_type, expr.key_expr)
        if isinstance(value_type, IntLiteralType) and expected_value is None:
            value_type = self.ctx.default_int_for_literal(value_type, expr.value_expr)
        if isinstance(key_type, FloatLiteralType):
            key_type = expected_key if is_float_type(expected_key) else FLOAT
        if isinstance(value_type, FloatLiteralType):
            value_type = expected_value if is_float_type(expected_value) else FLOAT

        # As the list/set element's check; key and value are decided
        # independently -- `{node.id: node}` moves the value but still
        # copies/warns the key.
        if key_moves or (expr.key_expr.loc is not None
                         and not isinstance(expected_key, AnyType)):
            self._warn_storage_element_copy(expr.key_expr, key_type,
                                            boundary_of(expr, "key_expr"))
        if value_moves or (expr.value_expr.loc is not None
                           and not isinstance(expected_value, AnyType)):
            self._warn_storage_element_copy(expr.value_expr, value_type,
                                            boundary_of(expr, "value_expr"))

        if expected_key is not None and key_type != expected_key:
            expr.key_expr = self.compat.coerce_expr(
                expr.key_expr, key_type, expected_key,
                "dict comprehension key", coercion_ctx=CoercionContext.INIT,
                target_is_storage_form=True,
                boundary=boundary_of(expr, "key_expr"))
            key_type = expected_key
        if expected_value is not None and value_type != expected_value:
            expr.value_expr = self.compat.coerce_expr(
                expr.value_expr, value_type, expected_value,
                "dict comprehension value", coercion_ctx=CoercionContext.INIT,
                target_is_storage_form=True,
                boundary=boundary_of(expr, "value_expr"))
            value_type = expected_value

        self.type_ops.validate_hashable_container_elem(key_type, "dict key", expr.loc)
        # A dict owns its keys and values, like every other container element.
        # Left uncollapsed a borrow marker renders a reference into the map
        # (`ordered_map<K, P&>`, `ordered_map<K, std::tuple<A, B&>>`), which
        # then ALIASES -- or dangles -- while the store's copy warning says
        # otherwise.
        key_type = owned_element_type(key_type)
        value_type = owned_element_type(value_type)
        expr.result_key_type = key_type
        expr.result_value_type = value_type
        self._track_pending_elem_field(expr, "result_key_type", key_type)
        self._track_pending_elem_field(expr, "result_value_type", value_type)
        return make_dict(key_type, value_type)

    def _resolve_comp_iterable(
        self, gen: TpyComprehensionGenerator, expr: TpyExpr
    ) -> TpyType:
        """Analyze the iterable and extract its element type (shared by all
        comprehensions): the comprehension's body, analyzed once whatever
        slot its element meets, so never at an overload probe's."""
        with self.ctx.consuming(gen.iterable, loop=True), \
                self.ctx.probe_slot_scope(False):
            iterable_type = self.analyze_expr(gen.iterable)
        self.ctx.consume_traversal(gen.iterable, gen.iterable)
        self.ctx.register_operation(PendingLoop(gen, Operand(
            iterable_type,
            receiver_is_readonly(self.ctx, gen.iterable, iterable_type))))
        inner = unwrap_readonly(iterable_type)
        # The implicit `__iter__()` call, as the for statement records it;
        # before the comp scope, where a target named like the source's root
        # would shadow the enclosing binding.
        _record_iter_receiver_mutation(
            self.ctx, gen.iterable,
            unwrap_readonly(unwrap_own(unwrap_ref_type(iterable_type))))
        # Each step of the clause is a call when it runs TPy code.
        if record_iteration_pull(self.ctx, gen.iterable, iterable_type):
            self.narrowing.invalidate_for_code_run()
        if isinstance(inner, TypeParamRef):
            bound = self.type_ops.get_type_param_bound(inner)
            if bound is not None and is_protocol_type(bound):
                inner = bound
        note_pending_elem_read(self.ctx, inner, gen.iterable)
        elem_type = IterableHelper(self.ctx).get_iterable_element_type(
            inner, loc=expr.loc)
        # Elements from a readonly iterable inherit readonly status, as the
        # for statement's variable does.
        if readonly_object(iterable_type):
            elem_type = make_readonly(elem_type)
        return elem_type

    def _enter_comp_scope(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        elem_type: TpyType,
        hint: SlotHint | tuple[SlotHint | None, SlotHint | None] | None,
    ) -> TpyType | tuple[TpyType, TpyType]:
        """Analyze the clauses and the element(s) in the comprehension's one
        scope, clause 0's iterable already analyzed (`elem_type` is its
        element) in the enclosing scope."""
        assert self.scopes is not None
        clause_types = [elem_type]
        # The comprehension's own scope: its targets are fresh names, so
        # the enclosing bindings' facts are hidden inside it and stand after
        # it, less what its body kills (`InitTracker.hidden`).
        scope = comp_scope(expr)
        assert scope is not None
        with self.init.hidden(
                scope.bound,
                lambda: self.ctx.fact_kills(
                    [], extra_exprs=[e for e, _ in scope.inner])), \
                self.scopes.comprehension_scope(
                    expr.generators) as inner_scope:
            # The clauses are loops: the comprehension is left after zero
            # iterations or wherever an iteration ends, and joined inside
            # the scope, whose end releases the iterators' loans.
            join = self.init.join()
            if not self.narrowing.source_provably_nonempty(
                    expr.generators[0].iterable):
                join.leave()
            result = self._enter_comp_clause(expr, 0, elem_type, inner_scope,
                                             hint, clause_types, join=join)
            join.close()
        self.set_step_route(expr, CompClauseRoute(tuple(clause_types)))
        return result

    def _step_comp_elements(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        hint: SlotHint | tuple[SlotHint | None, SlotHint | None] | None,
    ) -> TpyType | tuple[TpyType, TpyType]:
        """The slot step of a comprehension: its element(s) met at `hint`
        inside the scope they were analyzed in -- every clause's targets
        bound to the element types recorded then -- with none of the
        clauses' body (sources, filters, loans) run again."""
        assert self.scopes is not None
        route = self.ctx.analysis_records[expr].route
        assert isinstance(route, CompClauseRoute)
        clause_types = list(route.elem_types)
        scope = comp_scope(expr)
        assert scope is not None
        with self.init.hidden(scope.bound), \
                self.scopes.comprehension_scope(
                    expr.generators) as inner_scope:
            return self._enter_comp_clause(
                expr, 0, clause_types[0], inner_scope, hint, clause_types,
                step=True)

    def _enter_comp_clause(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        k: int,
        elem_type: TpyType,
        inner_scope: Scope,
        hint: SlotHint | tuple[SlotHint | None, SlotHint | None] | None,
        clause_types: list[TpyType],
        step: bool = False,
        join: FlowJoin | None = None,
    ) -> TpyType | tuple[TpyType, TpyType]:
        """Bind clause `k`'s targets and analyze what runs inside it: its
        filters, then the next clause or, in the innermost, the element(s);
        `join` collects where an iteration ends. A `step`
        (`_step_comp_elements`) binds the targets and meets the element(s)
        only."""
        assert self.scopes is not None
        gen = expr.generators[k]
        # unwrap_qualifiers (not unwrap_readonly) so a wrapped value-type
        # element still counts as value-type, matching the for-loop predicate
        # in sema/statements.py.
        names = gen.targets
        if not step:
            # Clause 0's source is evaluated in the enclosing scope, where a
            # name any clause binds is still the ENCLOSING binding; an inner
            # clause's source reads the comprehension's own variables.
            excluded = ([n for g in expr.generators for n in g.targets]
                        if k == 0 else [])
            self._register_comp_iter_loans(gen, names, excluded)
        if gen.unpack_vars is not None:
            if not step:
                gen.head = self._comp_clause_head(expr, gen, elem_type)
            bindings = [(u, t) for u, t in zip(gen.unpack_vars,
                                               gen.head.target_types)
                        if u is not None]
        else:
            bindings = [(gen.var, elem_type)]
        with ExitStack() as stack:
            for name, typ in bindings:
                stack.enter_context(
                    self.scopes.loop_var(inner_scope, name, typ,
                                         inner_scope.depth, is_foreach=True,
                                         binder=gen))
            self.ctx.func.comp_targets.extend(
                CompTarget(n, expr, k, inner_scope.depth) for n in names)
            try:
                result = self._analyze_comp_body(expr, k, inner_scope, hint,
                                                 clause_types, step, join)
            finally:
                # Re-read: a trial scope inside the body restores the
                # function state as a copy.
                comp_targets = self.ctx.func.comp_targets
                del comp_targets[len(comp_targets) - len(names):]
        if step:
            return result
        finish = _CompClauseFinish(self.ctx, expr, k, elem_type)
        cand = self.ctx.comp_candidates.get(gen)
        if cand is not None:
            # Both read what the step hands over, which waits for the
            # clause's consumption (`_settle_comp_consumption`).
            cand.finish = finish
        else:
            finish()
        return result

    def _comp_clause_head(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        gen: TpyComprehensionGenerator, elem_type: TpyType,
    ) -> TpyTupleUnpack:
        """The head of unpack clause `gen`: the for head's unpack of the
        clause variable (each step, of type `elem_type`, an `Own[tuple]`
        one taken apart), its targets stamped by the one per-target record
        (`unpack_target_records`) at what the step hands over."""
        step_t = unwrap_own(unwrap_ref_type(elem_type))
        # As the tuple-unpack statement reads a readonly tuple.
        readonly = isinstance(step_t, ReadonlyType)
        tup = unwrap_readonly(step_t)
        if not isinstance(tup, TupleType):
            raise self.ctx.error(
                f"Cannot unpack non-tuple type {elem_type}", expr)
        if len(gen.unpack_vars) != len(tup.element_types):
            raise self.ctx.error(
                f"Cannot unpack tuple of {len(tup.element_types)} "
                f"elements into {len(gen.unpack_vars)} targets", expr)
        value = TpyName(gen.var, loc=gen.iterable.loc)
        self.ctx.set_expr_type(value, elem_type)
        head = TpyTupleUnpack(targets=list(gen.unpack_vars), value=value,
                              is_loop_head=True, loc=gen.iterable.loc)
        head.step_handover = gen.step_handover
        line = gen.iterable.loc.line if gen.iterable.loc else None
        # An owning step's str/bytes head target stays owned, so a closure
        # capturing it keeps no view of the step (TODO.md "Closure capture
        # is a storage position").
        it_t = self.ctx.get_expr_type(gen.iterable)
        owning_step = bool(gen.step_handover) or (
            it_t is not None and iteration_yields_copies(self.ctx, it_t))
        for name, rec in zip(gen.unpack_vars, unpack_target_records(
                self.ctx, value, tup, readonly=readonly, consumed=True,
                borrowed=frozenset(), rebound=frozenset(),
                body_rebound=frozenset(),
                step=gen.step_handover)):
            # A str / bytes element the target does not take over is a view
            # of the step, as a for head's target is declared.
            fam = (view_family_for_type(rec.type)
                   if name is not None and not rec.owned and not owning_step
                   else None)
            # A literal element binds at its default type, as a for head's
            # target does.
            head.target_types.append(
                self._head_step_view(fam, name, line)
                if fam is not None and rec.type == fam.owned_type
                else resolve_int_literals(rec.type,
                                          self.ctx.default_int_for_literal))
            head.is_owned.append(rec.owned)
            head.is_ref.append(rec.ref)
            head.is_new.append(True)
            # A clause's value targets copy out of the step.
            head.is_const_ref.append(False)
            head.is_rebound.append(False)
        # A list-literal source's element is still pending here; its
        # targets follow the resolved cells, as the unpack statement's do.
        if any(contains_pending_leaf(t) for t in head.target_types):
            self.ctx.func.pending_elem_type_fields.append(
                (head, "target_types"))
        return head

    def _register_comp_iter_loans(self, gen: TpyComprehensionGenerator,
                                  names: list[str],
                                  excluded: list[str]) -> None:
        """The comprehension's iteration loan -- the one a `for` over the same
        source files, so its condition or element growing the source is
        diagnosed the same way.

        A source rooted at a name in `excluded` (`[grow(c) for c in c]`) is
        the ENCLOSING binding of that name, which the comprehension's own
        code cannot reach by name, so no loan is filed on it: inside the
        scope that name is the target."""
        iterable_type = self.ctx.get_expr_type(gen.iterable)
        assert iterable_type is not None
        loan = register_iteration_loans(self.ctx, IterHolder(gen),
                                        gen.iterable, iterable_type,
                                        excluded_roots=excluded)
        gen.iter_borrow_unplaceable = loan.unplaceable
        # Read before the targets are bound: a target may shadow the
        # source's root (`[n.bump() for n in n.kids]`).
        self.ctx.record_loop_sources(
            gen, gen.iterable,
            loan.sources,
            loan.elem_sources if gen.unpack_vars is not None else None)
        # The targets' element origin is not recorded here, so a view hoist
        # must not read the roots an earlier `for` over the same name left.
        for name in names:
            self.ctx.func.loop_var_iter_roots[name] = None

    def _analyze_comp_body(
        self,
        expr: TpyListComprehension | TpySetComprehension | TpyDictComprehension,
        k: int,
        inner_scope: Scope,
        hint: SlotHint | tuple[SlotHint | None, SlotHint | None] | None,
        clause_types: list[TpyType],
        step: bool = False,
        join: FlowJoin | None = None,
    ) -> TpyType | tuple[TpyType, TpyType]:
        """What clause `k` runs inside it; `clause_types` the element type
        each clause binds its targets to, filled in by the first analysis
        and met again by a step. Clause `k` is a loop body: it is entered
        with the facts its back edge kills dropped, as a `for` body is, each
        filter's facts hold for what follows it, and an iteration ends where
        a filter fails, where an inner clause runs zero times, or after the
        element(s) (`join`)."""
        if step:
            if k + 1 < len(expr.generators):
                return self._enter_comp_clause(
                    expr, k + 1, clause_types[k + 1], inner_scope, hint,
                    clause_types, step=True)
        else:
            assert join is not None
            self.init.apply_fact_kills(self.ctx.fact_kills(
                [], extra_exprs=_comp_clause_body(expr, k)))
            # The filters are the comprehension's body: analyzed once, at
            # their own slots, whatever slot the element meets.
            with self.ctx.probe_slot_scope(False):
                conditions = expr.generators[k].conditions
                passing: IdentitySet[TpyExpr] = IdentitySet()
                for cond in list(conditions):
                    branch = self.analyze_branch(cond)
                    # Decided before the filter's own facts hold.
                    taken = self.fold(cond)
                    join.leave(branch.on_false)
                    self.init.restore(branch.on_true)
                    if (taken is True and not self.ctx.trial_depth
                            and not _narrows(branch, True)):
                        # A filter that always passes filters nothing; its
                        # slot may hold its literal already.
                        passing.add(cond)
                        passing.add(self.live_part(cond))
                if passing:
                    conditions[:] = [c for c in conditions
                                     if c not in passing]
            if k + 1 < len(expr.generators):
                # The next clause's source runs once per element that passed
                # this clause's filters, with every outer target bound.
                elem_type = self._resolve_comp_iterable(
                    expr.generators[k + 1], expr)
                self._stamp_comp_source_facts(expr, k + 1, elem_type)
                clause_types.append(elem_type)
                if not self.narrowing.source_provably_nonempty(
                        expr.generators[k + 1].iterable):
                    join.leave()
                return self._enter_comp_clause(expr, k + 1, elem_type,
                                               inner_scope, hint, clause_types,
                                               join=join)
        if isinstance(expr, TpyDictComprehension):
            key_hint, value_hint = hint
            result: TpyType | tuple[TpyType, TpyType] = (
                self.analyze_expr_with_hint(expr.key_expr, key_hint),
                self.analyze_expr_with_hint(expr.value_expr, value_hint))
        else:
            result = self.analyze_expr_with_hint(expr.element_expr, hint)
        if join is not None:
            join.leave()
        return result

    def _analyze_and_strip(self, expr: TpyExpr, hint: SlotHint | None = None) -> TpyType:
        """Analyze an expression and strip sema-internal wrappers (Own/Ref).

        Used for container literal element types where the declared type
        should be the user-facing type, not the provenance-tagged expression type.
        """
        self.analyze_expr_with_hint(expr, hint)
        result = self.ctx.get_expr_type(expr)
        assert result is not None
        return result

    def _analyze_tuple_literal(
        self, expr: TpyTupleLiteral,
        element_hints: list[SlotHint | None] | None = None,
        coercion_ctx: CoercionContext | None = None,
    ) -> TupleType:
        """Analyze a tuple literal (expr, expr, ...). `coercion_ctx` says
        the tuple is coerced to the declared type the hints are the
        elements of, so each element is to its hint, in that context."""
        elem_types = []
        for i, elem in enumerate(expr.elements):
            elem_slot = element_hints[i] if element_hints and i < len(element_hints) else None
            if elem_slot is not None and elem_slot.type is None:
                # An open element: its closed parts type it, its type is
                # its own, as an unhinted element's.
                self.analyze_expr_with_hint(elem, elem_slot)
                elem_types.append(self.ctx.get_expr_type(elem))
            elif elem_slot is not None:
                hint = elem_slot.type
                analyzed = (self.analyze_at_slot(elem, elem_slot, coercion_ctx)
                            if coercion_ctx is not None
                            else self.analyze_expr_with_hint(elem, elem_slot))
                # Preserve Own[] from hint when the analyzed type matches
                if isinstance(hint, OwnType) and not isinstance(analyzed, OwnType):
                    analyzed = OwnType(analyzed)
                # Materialize a fresh-value element coercion (BigInt->fixed-int,
                # char->str) so it reaches codegen; other element coercions are
                # handled by the outer tuple compat + the tuple-literal slot
                # codegen, so this is a no-op for them.
                expr.elements[i], converts = (
                    self._materialize_narrowing_element_coercion(
                        elem, analyzed, hint, f"tuple element {i + 1}",
                        target_is_storage_form=False))
                # A fired coercion retypes the element to the hint it produced.
                elem_types.append(hint if converts else analyzed)
            else:
                self.analyze_expr(elem)
                # Use get_expr_type to strip expression-level OwnType/Ref:
                # the tuple's declared element type should be bare T,
                # not the provenance-tagged expression type.
                elem_types.append(self.ctx.get_expr_type(elem))
        return TupleType(tuple(elem_types))

    def _analyze_tuple_subscript(self, expr: TpySubscript, tuple_type: TupleType) -> TpyType:
        """Analyze tuple subscript: t[0], t[-1] with compile-time constant index."""
        index = expr.index
        n = len(tuple_type.element_types)
        # Register index type for codegen
        self.analyze_expr(index)
        idx = const_tuple_index(index)
        if idx is None:
            raise self.ctx.error(
                "Tuple index must be a compile-time integer literal", expr
            )
        # Resolve negative index
        original_idx = idx
        if idx < 0:
            idx += n
        # Range check
        if idx < 0 or idx >= n:
            raise self.ctx.error(
                f"Tuple index {original_idx} out of range for "
                f"tuple[{', '.join(str(t) for t in tuple_type.element_types)}] "
                f"(length {n})",
                expr,
            )
        return tuple_type.element_types[idx]

    def _warn_narrowed_lookup_arg(self, call: TpyMethodCall) -> None:
        """`warn_narrowed_lookup_key` at a container lookup method (the
        stub's `args=` "compared"): its first parameter is the
        compared one; a default value is stored, not compared."""
        if call.args:
            self._warn_narrowed_lookup(call.resolved_function_info,
                                       call.args[0])

    def _warn_narrowed_lookup(self, fi: 'FunctionInfo | None',
                              arg: TpyExpr) -> None:
        """`warn_narrowed_lookup_key` for `arg`, received as the first
        argument of `fi` -- a lookup method call's or a subscript's."""
        if (fi is None or fi.native_element_effect is not ElementEffect.LOOKUP
                or not fi.params):
            return
        if isinstance(arg, TpyCoerce):
            self.warn_narrowed_lookup_key(arg.actual_type, arg.expected_type,
                                          arg)
        else:
            key_type = self.ctx.get_expr_type(arg)
            if key_type is not None:
                self.warn_narrowed_lookup_key(key_type, fi.params[0].type, arg)

    def warn_narrowed_lookup_key(self, key_type: TpyType, slot_type: TpyType,
                                 node: TpyExpr) -> None:
        """A lookup key that narrows into the container's element type: a
        key outside that type raises OverflowError, where CPython finds no
        entry. The explicit conversion states it and silences this. A key
        whose type its function decides later is judged then."""
        if pending_leaves(strip_int(key_type)):
            self.pend.defer(node, (key_type, slot_type),
                            lambda ts: self.warn_narrowed_lookup_key(
                                ts[0], ts[1], node))
            return
        key = unwrap_readonly(key_type)
        slot = unwrap_readonly(slot_type)
        row = resolve_coercion(key, slot, CoercionContext.ARG)
        if row is None or not row.narrows_checked:
            return
        self.ctx.warning(
            f"lookup key narrows from {key} to {slot}: "
            f"a key outside {slot} raises OverflowError instead of not being "
            f"found; write {slot}(...) to convert it explicitly", node)

    def _analyze_subscript(self, expr: TpySubscript) -> TpyType:
        """Analyze subscript indexing `obj[index]` or slicing `obj[i:j]`.
        Every receiver but a tuple, a TypedDict, an enum class and a
        protocol answers as its explicit dunder call
        (`resolve_subscript_dunder`)."""
        expr.reset_dunders()
        # Enum name lookup: Color["Red"] -> Color (panics on invalid)
        owner = self.ctx.type_ref(expr.obj)
        if owner is not None and owner.kind == SymbolKind.ENUM:
            index_type = self.analyze_expr(expr.index)
            if not is_any_str_type(index_type):
                raise self.ctx.error(
                    f"Enum subscript index must be a string, got '{index_type}'",
                    expr,
                )
            expr.enum_from_name = owner.info
            return owner.info

        # A container literal's subscript is a call of its method, which
        # decides what the call does with the literal's open element
        # (`MethodAnalyzer.prepare_container_call`).
        with self.pend.list_sink(expr.obj):
            obj_type = self.analyze_expr(expr.obj)

        # Unwrap transparent wrappers -- Ref/Own don't affect subscript behavior
        inner_obj_type = unwrap_ref_type(obj_type)
        if isinstance(inner_obj_type, OwnType):
            inner_obj_type = inner_obj_type.wrapped

        # Tuple indexing: t[0], t[-1] -- compile-time constant index only
        actual_for_tuple = unwrap_readonly(inner_obj_type)
        if isinstance(actual_for_tuple, TupleType):
            elem = self._analyze_tuple_subscript(expr, actual_for_tuple)
            # Without projecting readonly onto the element, a write through
            # `t[i]` of a readonly tuple is silently accepted. A nested tuple
            # holding a reference carries it on: `t[0][1].n = v` writes the
            # object the readonly tuple refers to.
            if isinstance(inner_obj_type, ReadonlyType):
                elem = make_readonly(elem)
            return elem

        # TypedDict subscript: d["key"] -> field type (compile-time string literal only)
        actual_obj = unwrap_readonly(inner_obj_type)
        if isinstance(actual_obj, NominalType) and actual_obj.is_record:
            record_info = self.ctx.registry.get_record_for_type(actual_obj)
            if record_info and record_info.is_typed_dict:
                if not isinstance(expr.index, TpyStrLiteral):
                    raise self.ctx.error(
                        f"TypedDict '{actual_obj.name}' keys must be string literals", expr.index)
                key = expr.index.value
                type_subst = self.type_ops.build_type_substitution(actual_obj)
                for fld in record_info.fields:
                    if fld.name == key:
                        field_type = self.type_ops.field_type_at(fld.type,
                                                                 type_subst)
                        expr.typed_dict_field = key
                        # total=False: field is Optional[T], unwrap to T with runtime check
                        if isinstance(field_type, OptionalType):
                            expr.typed_dict_optional = True
                            field_type = field_type.inner
                        # Analyze the index expression so its type is recorded
                        self.analyze_expr(expr.index)
                        # A readonly TypedDict's field reads as a readonly
                        # record's field does (`_analyze_field_access`).
                        if readonly_access(obj_type):
                            field_type = make_readonly(field_type)
                        return make_ref(field_type)
                raise self.ctx.error(
                    f"TypedDict '{actual_obj.name}' has no key '{key}'", expr.index)

        readonly = isinstance(inner_obj_type, ReadonlyType)
        actual = actual_obj
        # Optional[T] index access uses runtime null checks for unproven access.
        if isinstance(actual, OptionalType):
            if actual.inner.is_value_type():
                raise self.ctx.error(f"Cannot index type {obj_type}", expr)
            self.ctx.warning(OPTIONAL_NONE_ACCESS_WARNING, expr)
            expr.none_use = NoneUse(NoneUseKind.SUBSCRIPT)
            actual = unwrap_readonly(actual.inner)

        # Protocol types - lookup __getitem__ return type
        if is_protocol_type(actual):
            ret = self.narrowing._get_protocol_getitem_type(actual)
            if ret is None:
                raise self.no_subscript_dunder(
                    actual, SubscriptDunder.SET if expr.is_write_target
                    else SubscriptDunder.GET, expr)
            if isinstance(expr.index, TpySlice):
                index = protocol_getitem_key(actual)
                if index is not None and not (is_basic_slice_type(index[1])
                                              or is_slice_type(index[1])):
                    raise self.ctx.error(self.compat.mismatch_text(
                        f"argument '{index[0]}'", [index[1]], SLICE), expr)
                raise self.ctx.error(
                    f"Slicing is not supported for {inner_obj_type}", expr)
            # One verdict for the key's coercion and the receiver's credit.
            whole_readonly = requirement_whole_readonly(*protocol_getitem(actual))
            self._protocol_subscript_key(expr, actual, whole_readonly)
            # A protocol method has no FunctionInfo: the credit is eager.
            if not expr.is_write_target and not whole_readonly:
                credit_implicit_receiver_call(
                    self.ctx, expr.obj, actual, None, "__getitem__", expr)
            if readonly:
                ret = make_readonly(ret)
            return make_ref(ret)

        record = self.ctx.registry.get_record_for_type(actual)
        if record is None:
            raise self.no_subscript_dunder(
                actual, SubscriptDunder.SET if expr.is_write_target
                else SubscriptDunder.GET, expr)
        sv = self.subscript_views(
            actual, SubscriptDunder.SET if expr.is_write_target
            else SubscriptDunder.GET)
        key_type = self.analyze_subscript_key(expr, sv)
        if self._positional_receiver(record) and not expr.slice_key:
            # Proven off the receiver and the key as written.
            self._check_subscript_bounds_safe(expr)
        if expr.is_write_target:
            # Typed by the store once its value is known
            # (`StatementAnalyzer`); until then, by the value the
            # `__setitem__` variants taking this key agree on.
            return self.subscript_store_hint(expr, sv, key_type)
        return self._subscript_read(expr, sv, readonly, key_type)

    def analyze_subscript_key(self, expr: TpySubscript,
                              sv: 'SubscriptViews') -> TpyType:
        """The key of subscript `expr` as written, typed once: a written
        slice as the `basic_slice` / `slice` it builds (its bounds
        converted into it), anything else as a call argument whose pending
        number stays open until the dunder's parameter receives it where
        its width cannot pick the variant (`number_arg_stays_open`) -- one
        its context types (a tuple literal) at the key parameter every
        variant of the dunder set `sv` declares, as the call hints it
        (`CallAnalyzer.probe_overload_args`)."""
        index = expr.index
        if isinstance(index, TpySlice):
            for bound, label in ((index.lower, "start"), (index.upper, "stop"),
                                 (index.step, "step")):
                if bound is not None:
                    # A bound is converted into the slice, whatever its width.
                    with self.pend.sink(bound):
                        bound_type = self.analyze_expr(bound)
                    if not is_any_int_type(bound_type):
                        raise self.ctx.error(
                            f"Slice {label} must be an integer type, got "
                            f"{bound_type}", bound)
            expr.slice_key = True
            expr.is_stepped_slice = index.step is not None
            return SLICE if index.step is not None else BASIC_SLICE
        hint = (self._shared_key_param(sv)
                if self.calls.context_typed(index) else None)
        # `t[k] op= v` passes the key to both dunder calls, each over its
        # own set and shape: it stays open only where neither width picks.
        gate = self.calls.number_arg_stays_open
        setter = (self.subscript_views(sv.receiver, SubscriptDunder.SET)
                  if expr.is_aug_target else None)
        stays_open = gate(sv.views, sv.shape, 0) and (
            setter is None or gate(setter.views, setter.shape, 0))
        with self.pend.sink(index if stays_open else None):
            key_type = (self.analyze_call_arg(index) if hint is None
                        else self.analyze_arg_at_param(index, hint, hint))
        if is_basic_slice_type(key_type) or is_slice_type(key_type):
            expr.slice_key = True
            expr.is_stepped_slice = is_slice_type(key_type)
        return key_type

    def subscript_views(self, receiver: TpyType,
                        kind: SubscriptDunder) -> SubscriptViews:
        """The dunder set of form `kind` on `receiver`, substituted at its
        type args: a subscript's analysis takes it once and hands it to
        the key hint, the store hint and the resolution."""
        record = self.ctx.registry.get_record_for_type(receiver)
        overloads = self.operators.dunder_overloads(record, kind.value)
        subst = self.type_ops.build_type_substitution(receiver)
        return SubscriptViews(
            receiver, kind, overloads,
            [self.type_ops.substitute_method_type_params(m, subst)
             if subst else m for m in overloads], subst)

    def _views_at(self, sv: SubscriptViews,
                  receiver: TpyType) -> SubscriptViews:
        """`sv`'s dunder set on `receiver` (a container literal's
        receiver as its preparation left it)."""
        return (sv if sv.receiver == receiver
                else self.subscript_views(receiver, sv.kind))

    def _shared_key_param(self, sv: SubscriptViews) -> TpyType | None:
        """The key parameter every variant of the dunder set `sv`
        declares, None when they differ."""
        return self.calls.shared_param_type(without_mutable_twins(
            [m for m in sv.views if sv.shape.binding(m) is not None]), 0,
            sv.shape)

    def _subscript_read(self, expr: TpySubscript, sv: SubscriptViews,
                        readonly: bool, key_type: TpyType) -> TpyType:
        """`t[k]`: the explicit `t.__getitem__(k)` call, its variant stamped
        on the node for the result type, the key's conversion, the render
        and the receiver's effects. A container literal's receiver and key
        take the call's container preparation first; the bounds proof of a
        positional element read is taken off the receiver and key as
        written."""
        receiver = sv.receiver
        pending = isinstance(receiver, PENDING_CONTAINER_TYPES)
        call_type = receiver
        if self.methods.prepares(receiver):
            args = [expr.index]
            prepared = self.methods.prepare_container_call(
                expr, expr.obj, receiver, SubscriptDunder.GET.value, args,
                evidence={0: key_type},
                what=self.describe_pending_use(expr.obj))
            expr.index = args[0]
            call_type = prepared.receiver
            if prepared.args is not None and prepared.args[0] is not None:
                key_type = prepared.args[0]
            if isinstance(receiver, PendingListType):
                # A repeat-sourced list is read by index (repeat_range has
                # no operator[], an Array does).
                info = self.ctx.list_literal(receiver.literal_id)
                if info and isinstance(info.expr, TpyListRepeat):
                    info.needs_indexing = True
        fi = self.resolve_subscript_dunder(
            expr, self._views_at(
                sv, unwrap_readonly(unwrap_ref_type(call_type))),
            readonly, [key_type])
        ret = fi.return_type
        if pending and fi.root.element_access is not None:
            # An element access hands out the literal's own part, its cells
            # still deciding it, not the value a method would.
            ret = self.type_ops.substitute_method_type_params(
                fi.root, self.type_ops.build_type_substitution(
                    receiver)).return_type
        if pending:
            ret = pending_elem_read(self.ctx, receiver, ret, expr)
        if fi.root.element_access is None:
            self._check_borrow_into_temporary(expr, ret)
        # A slice builds a value of its own; any other read refers to what
        # the receiver holds (or the call returns).
        return ret if expr.slice_key else make_ref(ret)

    def _protocol_subscript_key(self, expr: TpySubscript,
                                protocol: NominalType, readonly: bool) -> None:
        """The key of a subscript on a protocol receiver, received at its
        `__getitem__`'s index parameter as a call's argument is, the
        requirement whole-readonly per `readonly`; the bounds proof is taken
        off the key as written."""
        with self.pend.sink(expr.index):
            key_type = self.analyze_call_arg(expr.index)
        found = protocol_getitem_key(protocol)
        if found is None:
            return
        name, index = found
        info = protocol_info_of(protocol)
        getitem = FunctionInfo(
            name="__getitem__",
            params=protocol_param_infos([(name, index)], None),
            return_type=None, is_method=True,
            declared_readonly=readonly,
            originating_module=info.module or None)
        if is_any_int_type(index):
            self._check_subscript_bounds_safe(expr)
        expr.written_index = expr.index
        expr.index = self.compat.coerce_expr(
            expr.index, key_type, index, f"argument '{name}'",
            coercion_ctx=CoercionContext.ARG,
            param=self.calls.arg_param(getitem, name),
            boundary=subscript_boundary(expr, SubscriptDunder.GET.value, 0))

    @staticmethod
    def _positional_receiver(record: 'RecordInfo | None') -> bool:
        """Whether `record`'s element access takes a position (a list's,
        a str's index) rather than a key (a dict's): the bounds proof
        `0 <= i < len` is about a position only."""
        fi = element_access_getitem(record)
        return fi is not None and is_any_int_type(fi.params[0].type)

    def subscript_store_hint(self, expr: TpySubscript, sv: SubscriptViews,
                             key_type: TpyType) -> TpyType:
        """The type a store target `t[k]` has before its `__setitem__` is
        resolved: the value parameter every variant the key can be passed
        to declares (`CallAnalyzer.admitted_overloads`, substituted at the
        receiver), else `UnknownElementType`, which hints the value
        nothing."""
        receiver, views = sv.receiver, sv.views
        if not views:
            raise self.no_subscript_dunder(receiver, sv.kind, expr)
        survivors = self.calls.admitted_overloads(views, sv.shape,
                                                  {0: key_type})
        values = {store_slot_type(m) for m in survivors}
        if len(values) != 1:
            return UnknownElementType()
        value = values.pop()
        elem = receiver.get_element_type()
        if store_takes_elements(survivors[0]) and elem is not None:
            # A protocol types no literal (a slice store's
            # `Iterable[Own[T]]`): the value is hinted as a list of the
            # receiver's elements, which the protocol then takes.
            return make_list(unwrap_own(elem))
        return make_ref(value)

    def resolve_subscript_dunder(
            self, expr: TpySubscript, sv: SubscriptViews, readonly: bool,
            arg_types: list[TpyType],
            args: 'list[TpyExpr] | None' = None,
            stored: 'list[TpyExpr] | None' = None,
            value_hint: 'TpyType | None' = None) -> 'FunctionInfo':
        """Resolve the dunder set `sv` of subscript `expr` exactly as the
        explicit `t.__getitem__(k)` / `__setitem__(k, v)` / `__delitem__(k)`
        call resolves it (`CallAnalyzer.rank_method_call`), so both stamp
        one winner. The key is received at the winner's parameter in place
        on the node -- a written slice builds the slice the variant takes
        instead -- and the further `args` with it. A plain store's value,
        `stored` (one expression, written back in place), is received here
        too where the winner's value parameter takes its elements (a slice
        store's `Iterable[Own[T]]`); any other is received by the store,
        which passes it all the same; a value its context typed with
        `value_hint` ranks at it, as an argument hinted by its call's
        survivors does, and is received at its own type. A read is
        credited on a record receiver here, a store or `del` by its
        statement."""
        kind, receiver = sv.kind, sv.receiver
        name = kind.value
        overloads, views, type_subst = sv.overloads, sv.views, sv.subst
        if not overloads:
            raise self.no_subscript_dunder(receiver, kind, expr)
        recv_view = make_readonly(receiver) if readonly else receiver
        ranked = self.calls.ranked_arg_types(arg_types, type_subst.values())
        if not isinstance(expr.index, TpySlice) and self.calls.context_typed(
                expr.index):
            # A key its context types was hinted with the key parameter
            # every variant declares (`_shared_key_param`), and ranks at it.
            hint = self._shared_key_param(sv)
            if hint is not None:
                ranked[0] = self.calls.ranked_at_slot(ranked[0], hint)
        if value_hint is not None:
            ranked[1] = self.calls.ranked_at_slot(ranked[1], value_hint)
        admitted = self.calls.admitted_overloads(
            views, sv.shape, {0: ranked[0]}, twins_as_one=False)
        keyed = [m for m, v in zip(overloads, views)
                 if any(v is a for a in admitted)]
        readonly_recv = receiver_is_readonly(self.ctx, expr.obj, recv_view)
        method: FunctionInfo | None = None
        const_receiver = False
        own_subst: 'dict[str, TpyType] | None' = None
        if len(overloads) == 1:
            # One variant: received as a call to it alone is.
            if CallShape(len(ranked)).binding(overloads[0]) is not None:
                method = overloads[0]
            if method is not None and any(tp not in type_subst
                                          for tp in method.type_params):
                # Its own type parameters bound as the ranking binds them.
                sole, _ = self.calls.rank_method_call(
                    name, views, ranked, [expr.index, *(args or [])], expr,
                    readonly_receiver=readonly_recv)
                own_subst = sole.subst if sole is not None else None
        else:
            ranked_cand, const_receiver = self.calls.rank_method_call(
                name, views, ranked, [expr.index, *(args or [])], expr,
                readonly_receiver=readonly_recv)
            winner = ranked_cand.matched if ranked_cand is not None else None
            own_subst = ranked_cand.subst if ranked_cand is not None else None
            if winner is not None:
                method = overloads[next(i for i, v in enumerate(views)
                                        if v is winner)]
        found = (self.operators.bind_winner(method, type_subst, own_subst)
                 if method is not None else None)
        if found is None:
            # A variant a member filling a `@readonly` requirement without
            # the declaration refuses is refused as its explicit call is,
            # naming the member.
            hint = self.calls.readonly_fill_note(views, ranked)
            if not hint:
                self._raise_subscript_mismatch(expr, sv, ranked, arg_types)
            self.calls.raise_no_match(name, views, ranked,
                                      [expr.index, *(args or [])], expr,
                                      hint=hint)
        method, subst = found.method, found.subst
        if isinstance(expr.index, TpySlice) and not any(
                m is method for m in keyed):
            # A written slice is not received at the winner's parameter
            # (it builds the slice the variant takes), so a variant it
            # cannot be passed to is no answer. A ranked winner is always
            # admitted (`CallRanking.admits`), so this is a sole variant the
            # key position refuses: the mismatch raises there.
            self._raise_subscript_mismatch(expr, sv, ranked, arg_types)
            raise AssertionError("a written slice no variant admits is "
                                 "the key's mismatch")
        fi = self._bound_variant(method, subst)
        expr.written_index = expr.index
        received = [expr.index, *(args or [])]
        value_received = stored is not None and store_takes_elements(fi)
        if value_received:
            assert stored is not None
            received.append(stored[0])
        types = list(arg_types[:len(received)])
        params = list(fi.params[:len(received)])
        labels: list[str | None] = [
            self.subscript_arg_context(expr, receiver, i, [fi])
            for i in range(len(received))]
        boundaries = [subscript_boundary(expr, kind.value, p,
                                         value=value_received
                                         and p == len(received) - 1)
                      for p in range(len(received))]
        if isinstance(expr.index, TpySlice):
            # The slice is built at the variant's slice type as written.
            received, types, params = received[1:], types[1:], params[1:]
            labels = labels[1:]
            boundaries = boundaries[1:]
        self.calls.receive_winner_args(None, received, types, params,
                                       method.root, call=expr,
                                       contexts=labels,
                                       boundaries=boundaries)
        if not isinstance(expr.index, TpySlice):
            expr.index = received.pop(0)
            if self.ctx.slot_step_commits():
                self._warn_narrowed_lookup(fi, expr.index)
        if value_received:
            assert stored is not None
            stored[0] = received.pop()
        if args:
            args[:] = received
        expr.dunders = expr.dunders.stamped(kind, fi)
        if const_receiver:
            expr.const_dunders |= {kind}
        if answers_as_call(receiver):
            # Recorded as its explicit call's: what the key and a store's
            # value pass it, each at its parameter (a written slice holds
            # the key's place, passing nothing a write could reach).
            self.calls.commit_facts(
                expr, fi, CallOperands(
                    fi, expr.obj, [expr.index, *(args or [])]
                    + (stored if stored is not None else [])))
            if kind is SubscriptDunder.GET:
                credit_implicit_receiver_call(
                    self.ctx, expr.obj, receiver, method, name, expr)
        return fi

    def subscript_arg_context(self, expr: TpySubscript, receiver: TpyType,
                              i: int,
                              variants: Sequence[FunctionInfo]) -> str | None:
        """How a diagnostic names argument `i` of subscript `expr`'s
        dunder call on `receiver` (the key, then a store's value): where
        the parameter's name is not the user's to see -- a builtin stub's
        -- in the subscript's terms, the key by the receiver and the name
        the `variants` give it (`list index`, `dict key`), the value as
        the store (`slice assignment`); elsewhere by the name the
        `variants` give it, `subscript key` / `subscript value` when
        they disagree. None keeps the parameter's one name."""
        names = {f.params[i].name for f in variants}
        record = self.ctx.registry.get_record_for_type(receiver)
        if record is not None and record.stub_names_hidden:
            if i > 0:
                return "slice assignment" if expr.slice_key else "assignment"
            if len(names) == 1:
                return f"{record.name} {names.pop()}"
        if len(names) == 1:
            return None
        return "subscript key" if i == 0 else "subscript value"

    def _raise_subscript_mismatch(self, expr: TpySubscript,
                                  sv: SubscriptViews, ranked: list[TpyType],
                                  arg_types: list[TpyType]) -> None:
        """No variant of `sv` takes subscript `expr`'s arguments (typed
        `arg_types`, ranked at `ranked`): the mismatch at the first
        position no variant admitting the earlier ones accepts, in the
        words a call to one variant reports it with, naming every parameter
        type the variants declare there. When each position is admitted by
        some variant (a value the ranking takes loosely, a pending literal),
        the last one is checked as a call to one variant checks it against
        the one type the variants declare there; returns when that passes,
        the call refused as a whole."""
        views, n, shape = sv.views, len(ranked), sv.shape
        survivors = self.calls.admitted_overloads(views, shape, {},
                                                  twins_as_one=False)
        at: int | None = None
        for i in range(n):
            taking = self.calls.admitted_overloads(
                views, shape, {j: ranked[j] for j in range(i + 1)},
                twins_as_one=False)
            if not taking:
                at = i
                break
            if i < n - 1:
                survivors = taking
        if not survivors:
            return
        i = n - 1 if at is None else at
        context = (self.subscript_arg_context(expr, sv.receiver, i, survivors)
                   or f"argument '{survivors[0].params[i].name}'")
        ptypes: list[TpyType] = []
        for f in survivors:
            # An `Own` in the stub's parameter (a slice store's
            # `Iterable[Own[T]]`) says how it takes the value, not what
            # it takes.
            t = unwrap_own(unwrap_ref_type(f.params[i].type))
            if isinstance(t, NominalType):
                t = strip_own_type_args(t)
            if t not in ptypes:
                ptypes.append(t)
        # A type another listed one takes (`basic_slice` at `slice`) is
        # named by it.
        admits = self.calls.ranking().admits
        shown = [t for t in ptypes
                 if not any(u != t and admits(t, u) and not admits(u, t)
                            for u in ptypes)]
        if at is None:
            if len(shown) == 1:
                store = sv.kind is SubscriptDunder.SET and i == n - 1
                self.compat.check_type_compatible(
                    arg_types[i], shown[0], context, expr.loc,
                    coercion_ctx=(CoercionContext.ASSIGN if store
                                  else CoercionContext.ARG))
                return
            # The filter admits an undecided container literal anywhere;
            # one no listed type takes is the mismatch all the same.
            cell = self.calls.ranking().cell
            if any(cell(ranked[i], t) is not None for t in shown):
                return
        # A written slice is the Python slice, whichever slice type TPy
        # builds for it.
        got = (SLICE if i == 0 and isinstance(expr.index, TpySlice)
               else unwrap_own(unwrap_ref_type(arg_types[i])))
        raise self.ctx.error(self.compat.mismatch_text(context, shown, got),
                             expr)

    def no_subscript_dunder(self, receiver: TpyType, kind: SubscriptDunder,
                            loc: 'TpyExpr | TpyStmt') -> Exception:
        """The error of subscript form `kind` on `receiver`, whose type
        defines no such dunder. It states the static fact: CPython may
        still answer the form (a namedtuple indexes), the TPy type does
        not."""
        what = {SubscriptDunder.GET: "is not subscriptable",
                SubscriptDunder.SET: "does not support item assignment",
                SubscriptDunder.DEL: "does not support item deletion"}[kind]
        shown = self.compat.call_type_text(
            unwrap_readonly(unwrap_ref_type(receiver)))
        return self.ctx.error(f"Type '{shown}' {what}", loc)

    def _bound_variant(self, method: FunctionInfo,
                       subst: dict[str, TpyType | int]) -> FunctionInfo:
        """The subscript variant `method` as its subscript calls it:
        substituted at the receiver (`subst`, int-kind args included), its
        template placeholders resolved by the type args, and carrying its
        unchecked twin bound the same way."""
        types = {k: v for k, v in subst.items() if isinstance(v, TpyType)}

        def bound(f: FunctionInfo) -> FunctionInfo:
            if subst:
                f = self.type_ops.substitute_method_type_params(f, subst)
            return self.calls.resolve_template_placeholders(f, types)
        fi = bound(method)
        if method.unchecked_twin is None:
            return fi
        twin = bound(method.unchecked_twin)
        return (fi if fi.unchecked_twin is twin
                else dc_replace(fi, unchecked_twin=twin, canonical_fi=fi.root))

    def _check_borrow_into_temporary(self, expr: TpySubscript,
                                     ret: TpyType) -> None:
        """The accessor hands back a borrow (`T*`) into the receiver, valid
        only while the receiver lives. An rvalue receiver (a temporary) dies
        at the end of the full-expression, so the borrow would dangle. A
        pointer-repr Optional is always a reference type, which TPy never
        silently copies -- there is no valid non-copying result to hand
        back. Reject loudly until the general borrow/liveness pass
        (BUGS.md rvalue-subscript entry) replaces this with scope-based
        reasoning."""
        actual_ret = unwrap_readonly(ret)
        if return_type_is_cpp_ref(actual_ret):
            return
        if (pointer_repr_optional(actual_ret) is not None
                and is_rvalue_source(self.ctx, expr.obj)):
            raise self.ctx.error(
                "subscript into a temporary would dangle: the accessor returns "
                "a borrow into the receiver, which is freed at the end of this "
                "expression -- bind the receiver to a local first", expr)

    @staticmethod
    def _is_formattable(t: TpyType) -> bool:
        """True for the scalars an f-string formats directly, which keep
        their own format-spec meaning (the rest format their str() text).
        An IntEnum formats as its int; any other enum formats its str()."""
        return (is_numeric_type(t) or is_char_type(t) or is_any_str_type(t)
                or isinstance(t, (IntLiteralType, FloatLiteralType))
                or is_value_text_enum_type(t))

    def _is_fstring_renderable(self, t: TpyType, repr_only: bool = False) -> bool:
        """True if t can appear in an f-string slot: it has the text
        (`!r`: the repr) str() / repr() would give it."""
        return self.protocols.type_conforms_to_protocol(
            t, REPRESENTABLE_PROTOCOL if repr_only else STRINGABLE_PROTOCOL)

    def _analyze_fstring(self, expr: TpyFString) -> TpyType:
        """Analyze f-string parts and return STR (owned string)."""
        for part in expr.parts:
            if isinstance(part, TpyFStringValue):
                # Any int renders; a format spec needs the width now.
                with self.pend.sink(part.expr if part.format_spec is None
                                    else None):
                    part_type = self.analyze_expr(part.expr)
                if is_pending_num(part_type):
                    continue
                resolved = unwrap_readonly(part_type)
                if isinstance(resolved, OwnType):
                    resolved = resolved.wrapped
                conv = part.conversion
                shown = self._user_type_name(unwrap_readonly(
                    unwrap_ref_type(unwrap_send_sync(resolved))))

                if conv == FSTRING_CONV_REPR:
                    if not self._is_fstring_renderable(resolved, repr_only=True):
                        raise self.ctx.error(
                            f"Type {shown} cannot use !r conversion (no __repr__ method)",
                            part.expr,
                        )
                elif conv == FSTRING_CONV_STR:
                    if not self._is_fstring_renderable(resolved):
                        raise self.ctx.error(
                            f"Type {shown} cannot use !s conversion"
                            " (no __str__ or __repr__ method)",
                            part.expr,
                        )
                elif not self._is_fstring_renderable(resolved):
                    raise self.ctx.error(
                        f"Type {shown} cannot be used in f-string"
                        " (no __str__ or __repr__ method)",
                        part.expr,
                    )
                self._check_fstring_spec(part, resolved, shown)
        return STR

    def _check_fstring_spec(self, part: TpyFStringValue, resolved: TpyType,
                            shown: str) -> None:
        """A spec on a scalar keeps the scalar's meaning; anywhere else it
        applies to the str() text, which TPy renders where CPython would call
        the held value's __format__ -- loud unless `!s`/`!r` says so."""
        fields = part.format_spec_fields
        direct = (part.conversion == FSTRING_CONV_NONE
                  and self._is_formattable(resolved))
        if fields is None:
            if part.conversion == FSTRING_CONV_NONE and not direct:
                for held in text_leaves(resolved):
                    if self._has_format(held):
                        self.ctx.warning(
                            f"{self._user_type_name(held)} has __format__,"
                            " which TPy does not call: the f-string formats"
                            " its str() text; write {v!s} to state that",
                            part.expr)
                        break
            return
        if direct:
            if is_big_int_type(resolved) or isinstance(resolved, IntLiteralType):
                raise self.ctx.error(
                    "Format specs on int are not yet supported (use a fixed-width type like int32)",
                    part.expr,
                )
            return
        spec = part.format_spec
        reason = _text_spec_error(fields)
        if reason is not None:
            raise self.ctx.error(
                f"Format spec ':{spec}' cannot apply to text: {reason}"
                " (only fill, alignment, width, precision and 's' format"
                " a str() / repr() text)", part.expr)
        # Enum.__format__ formats the str() text, so TPy's text agrees.
        if part.conversion == FSTRING_CONV_NONE and not is_enum_type(resolved):
            self.ctx.warning(
                f"format spec on {shown} pads its str() text; CPython passes"
                f" it to the value's __format__ (write {{v!s:{spec}}} to"
                " state that)", part.expr)

    def _has_format(self, t: TpyType) -> bool:
        record = self.ctx.registry.get_record_for_type(t)
        return (record is not None and not record.is_native
                and self.ctx.registry.mro_method_definer(
                    record, "__format__") is not None)

    # --- Lambda expressions ---

    def _analyze_lambda(self, expr: TpyLambda) -> TpyType:
        """Analyze a lambda without a type hint -- error (types cannot be inferred)."""
        raise self.ctx.error(
            "Lambda parameter types cannot be inferred without context. "
            "Pass the lambda to a function that accepts Fn[...] or Callable[...] type",
            expr
        )

    def _analyze_lambda_with_fn_hint(self, expr: TpyLambda,
                                     fn_hint: SlotHint | CallableType,
                                     *, as_class: str | None = None,
                                     factory_of: str | None = None,
                                     open_result: bool = False
                                     ) -> CallableType:
        """Analyze a lambda with a Fn/Callable type hint providing parameter types.

        `as_class` names the class a synthesized factory lambda stands for,
        so its diagnostics speak of the class name the user wrote;
        `factory_of` is that name inside the wrapped analysis, for the
        deferred borrow-result check (`LambdaResultCheck`). Where the
        hint's return is inferred (`SlotHint`), the parameters still type the
        lambda's, but a body that returns an int where the hint returns a
        float keeps its int return. `open_result`: the body runs with its
        result open whatever the hint's return, and the lambda hands back
        its own result form (`lambda_result_form`).
        """
        fn_slot = SlotHint.of(fn_hint)
        fn_type = fn_slot.shape
        assert isinstance(fn_type, CallableType)
        if as_class is not None:
            origin = f"'{as_class}' used as a '{fn_type}'"
            try:
                return self._analyze_lambda_with_fn_hint(
                    expr, fn_slot, factory_of=as_class,
                    open_result=open_result)
            except _LambdaResultMismatch as e:
                raise SemanticError(
                    f"{origin} constructs a '{e.body_type}', which is not "
                    f"compatible with its result type "
                    f"'{fn_type.return_type}'", e.loc) from None
            except SemanticError as e:
                raise SemanticError(f"{origin}: {e.message}", e.loc) from None
        type_name = "Fn" if is_fn_type(fn_type) else "Callable"
        if len(expr.param_names) != len(fn_type.param_types):
            raise self.ctx.error(
                f"Lambda has {len(expr.param_names)} parameter(s) but "
                f"{type_name} type expects {len(fn_type.param_types)}",
                expr
            )

        expr.inferred_param_types = list(fn_type.param_types)
        # A lambda's reads of the enclosing locals are captures, typed where
        # the lambda is written: its body, met again at each slot until it
        # is analyzed once, settles them whatever slot it meets.
        with self.ctx.probe_slot_scope(False):
            self.pend.settle_names(
                collect_name_refs(expr.body, into_lambdas=True)
                - set(expr.param_names), expr, "captured by a lambda")

        # Save outer scope locals for capture filtering
        outer_locals = set(self.ctx.func.definitely_assigned)
        outer_scope = self.ctx.func.current_scope
        # Each capture by the binding it reads here, before the parameters
        # shadow any: what a write in the body must reach to write it.
        writes = LambdaWrites({
            name: self.ctx.binding_site(name)
            for name in (collect_name_refs(expr.body, into_lambdas=True)
                         - set(expr.param_names)) & outer_locals})

        # A truth test's callback handed the value in its storage form
        # (`NodeBinding.fed`).
        fed = fn_slot.callable_fit_at(expr).fed
        expr.param_sites = [LambdaParamSite(element_fed=i in fed)
                            for i in range(len(expr.param_names))]
        # The parameters are names of the lambda's own scope: the enclosing
        # bindings' facts are hidden in its body. The body does not run here,
        # so nothing it kills is replayed.
        with self.init.hidden(frozenset(expr.param_names)), \
                self.scopes.lambda_scope(expr) as scope:
            for pname, ptype, site in zip(expr.param_names,
                                          fn_type.param_types,
                                          expr.param_sites):
                scope.define(pname, ptype)
                register_binder(self.ctx, scope, pname, site)
                if self.ctx.func.current_ns:
                    self.ctx.func.current_ns.bind_variable(pname, ptype)
                self.ctx.func.definitely_assigned.add(pname)

            # The body is the lambda's return value, so it takes the return
            # slot as its hint like a `return` statement does; a slot still
            # being inferred from the body hints only its closed parts
            # (`tuple[H, int32]`: the second element is an int32).
            ret_hint = fn_type.return_type
            ret_slot = fn_slot.map(callable_return)
            self.ctx.lambda_writes.append(writes)
            try:
                ret_open = (ret_slot is not None and not ret_slot.is_closed
                            and not (isinstance(ret_hint, TypeParamRef)
                                     and ret_hint.name in ret_slot.open_params))
                if ret_open:
                    body_type = self.analyze_expr_with_hint(expr.body, ret_slot)
                elif (ret_hint is None or isinstance(ret_hint, VoidType)
                        or open_result or contains_type_param(ret_hint)):
                    body_type = self.analyze_expr(expr.body)
                else:
                    body_type = self.analyze_expr_with_hint(expr.body, ret_slot)
            finally:
                self.ctx.lambda_writes.pop()
            # The last analysis of the body is the one its code is from.
            self.ctx.nested_def_writes[expr] = ClosureWrites(
                expr, tuple(writes.marks))

        # Detect captures: names in body that are local variables from the outer scope
        # (not lambda params, not global functions, not builtins)
        param_set = set(expr.param_names)
        # A nested lambda reads through this one, which must hold what the
        # nested one captures.
        free_names = collect_name_refs(expr.body, into_lambdas=True)
        captured = sorted((free_names - param_set) & outer_locals)
        expr.captured_names = captured
        expr.body_captures = (outer_scope.body_reads(captured)
                              if outer_scope is not None else tuple(captured))
        self.ctx.record_closure_captured_defs(expr, captured)
        # Callable context: captures must be by value (std::function can escape).
        # Fn (template) stays inline; captures by reference are safe.
        if isinstance(fn_type, CallableType) and not fn_type.is_template:
            expr.captures_by_value = True
        # Send/Sync frame fact: classify the capture list so conversion
        # sites (Send[Callable[...]] slots) can consult the concrete frame.
        # A captured receiver is by-ref in every mode: codegen captures
        # `this` (an alias), never a copy -- must classify non-Send.
        by_ref = not expr.captures_by_value
        self_is_receiver = (self.ctx.receiver_self_in_scope()
                            and "self" in expr.body_captures)
        expr.frame_type = build_closure_frame([
            (name, self._lookup_capture_type(name),
             by_ref or (name == "self" and self_is_receiver))
            for name in captured
        ])

        # Check return type compatibility (allow implicit coercions like int literal -> int32)
        open_ret = open_result or isinstance(fn_type.return_type, TypeParamRef)
        if open_ret or self._hint_converts_int(body_type, ret_slot):
            # Hint has unresolved type param (e.g. from generic builtin map[T,U]):
            # use the body's inferred type and return a concrete CallableType.
            # An inferred hint's float return does not convert an int body
            # either: the lambda returns what its body does.
            # Resolve IntLiteralType so overload resolution sees a concrete
            # int type. An open result is the lambda's own: a default int
            # that does not fit warns, as for `x: _ = 5000000000`.
            if isinstance(body_type, IntLiteralType):
                body_type = self.ctx.default_int_for_literal(
                    body_type, warn_node=expr.body if open_result else None)
            elif open_ret:
                body_type = self.lambda_result_form(expr, body_type,
                                                    factory_of)
                if (fn_type.result_form() is CallableResultForm.OPEN_BARE
                        and not bare_open_carries(body_type)):
                    # A bare open result is `val_or_ref_t<U>`: it holds an
                    # Optional or union pointer form's storage, never the
                    # borrow, so the lambda hands back its own copy (warned
                    # by `_check_lambda_result_copy`).
                    body_type = OwnType(unwrap_readonly(body_type))
            else:
                # A literal body takes the return hint where that converts
                # nothing, its default elsewhere; a pending literal returns
                # the container it resolves to.
                body_type = self._resolve_literal_type(self._select_default_type(
                    self._resolve_literals_with_hint(unwrap_own(body_type),
                                                     ret_slot)))
            expr.inferred_return_type = body_type
            self._note_lambda_param_sites(expr, body_type)
            self._check_closure_result_roots(expr, fn_type, expr,
                                             fn_slot.member)
            self.compat.check_view_return_dangle(expr.body, body_type, expr.loc)
            self._queue_lambda_borrow_check(expr, body_type, None,
                                            factory_of)
            self._lambda_result_sink(expr, body_type)
            return CallableType(tuple(fn_type.param_types), body_type,
                                fn_type.is_template)
        if body_type != fn_type.return_type:
            try:
                self.compat.check_type_compatible(
                    body_type, fn_type.return_type,
                    "lambda return", loc=expr.loc,
                    boundary=boundary_of(expr, "body"))
            except SemanticError:
                if self.pend.list_cells(body_type) is not None:
                    # The refusal names the list and its annotation.
                    raise
                shown = self.compat.diag_type(body_type)
                err = self.ctx.error(
                    f"Lambda body type '{shown}' is not compatible with "
                    f"expected return type '{fn_type.return_type}'",
                    expr)
                raise _LambdaResultMismatch(err.message, err.loc, shown)
        self.compat.check_view_return_dangle(expr.body, fn_type.return_type, expr.loc)
        # The lambda's result is the slot's contract, read as a def's
        # declared return: a bare reference type is a borrow.
        contract = fn_type.closure_return()
        self._check_closure_result_roots(expr, fn_type, expr, fn_slot.member)
        self._queue_lambda_borrow_check(expr, contract, fn_type, factory_of,
                                        fn_slot.member)
        self._lambda_result_sink(expr, contract)
        if not isinstance(fn_type.return_type, VoidType):
            expr.body = self.compat.coerce_expr(
                expr.body, body_type, fn_type.return_type, "lambda return",
                coercion_ctx=CoercionContext.RETURN, is_return=True,
                boundary=boundary_of(expr, "body"))

        expr.inferred_return_type = contract
        self._note_lambda_param_sites(expr, contract)
        return fn_type

    def _note_lambda_param_sites(self, expr: TpyLambda,
                                 result: TpyType) -> None:
        """Queue each parameter's binding site for the post-fixpoint const
        decision (`resolve_loop_bindings`): a parameter passed by mutable
        reference may bind const when nothing writes through it. A lambda
        handing back a mutable borrow keeps its formals mutable -- its
        caller may write through the result, which credits no parameter."""
        lends_mutable = (result_lends(result)
                         and not is_readonly_result_type(result))
        for ptype, site in zip(expr.inferred_param_types, expr.param_sites):
            # A truth test's callback parameter refers to the tested value,
            # whatever form a parameter of its type takes
            # (`TpyLambda.truth_callback`).
            refers = ptype.is_ref_param() or (
                expr.truth_callback
                and (pointer_param_form(ptype)
                     or ptype.param_passing() is ParamPassing.MUT_REF))
            self.ctx.loop_binders.append((site, (
                not lends_mutable
                and not isinstance(ptype, ReadonlyType) and refers
                and worth_const_ref(ptype))))

    def _check_closure_result_roots(
            self, closure: 'TpyLambda | TpyNestedDef', slot: CallableType,
            site: TpyExpr, member: 'ClassMember | None') -> None:
        """The root check (`_check_callable_result_roots`) of a lambda or
        nested def at a committed `Callable` slot that may return a borrow:
        now where the slot's result is one, else -- a result naming this
        body's open `T` (`T`, `readonly[T]`), which only the instantiation
        makes a borrow or not -- recorded for the instantiation to answer
        (`own_copy.OpenClosureCapture`)."""
        if slot.is_template or not self.ctx.slot_step_commits():
            return
        if slot.returns_borrow():
            self._check_callable_result_roots(closure, slot, site, member)
            return
        open_params = self.ctx.body_open_type_params()
        named = inner_type_param_names(slot.return_type) & open_params
        if not named or self.ctx.trial_depth:
            return
        try:
            self._check_callable_result_roots(closure, slot, site, member)
        except SemanticError as err:
            owner, _ = self.ctx.open_param_owner(named)
            what = ("the lambda" if isinstance(closure, TpyLambda)
                    else f"nested def '{closure.func.name}'")
            self.ctx.add_own_copy_obligation(own_copy.OpenClosureCapture(
                slot, err.message, getattr(err.loc, "line", None), owner,
                what))

    def _check_callable_result_roots(
            self, closure: 'TpyLambda | TpyNestedDef',
            slot: CallableType, site: TpyExpr,
            member: ClassMember | None = None) -> None:
        """A lambda or nested def at a `Callable` slot whose result is a
        borrow: only its signature decides, and the borrow may point into
        its arguments only (a global or static storage aside). A nested def
        that captures state (`_captured_state`) has a signature that cannot
        promise that, nor has a lambda whose result is such a def's result;
        a capture-free one is judged by its signature as a module function
        is. A lambda's body names only its parameters and captures, and
        each call in it is read off its callee's signature
        (`ContractReturnLend`), never its body, so the verdict does not
        depend on which body was analyzed first. A call through a callable
        value is read so only under rule R: any other result that may point
        (`unrooted_callable_result`) is refused. A capture -- copied into
        the std::function, or held by reference (`self`, a reference-type
        parameter) -- is storage the caller never handed it. `member`: the
        class member the slot is, which a refusal names."""
        named, owned = callable_slot_spelling(slot, member,
                                              self.compat.shown_type)
        if not isinstance(closure, TpyLambda):
            state = _captured_state(self.ctx, closure)
            if state is not None:
                raise self._stateful_callable_error(
                    f"'{closure.func.name}'", f"it captures {state}",
                    "its signature", "Take it as an Fn parameter, or make "
                    "it a module function or a lambda", named, site)
            return
        params = set(closure.param_names)
        captured = set(closure.captured_names) - params
        own_siblings = self.ctx.func.closure_captured_defs.get(closure) or {}
        for leaf in (leaf for part in self._returned_parts(closure.body)
                     for leaf in leaves(part, ContractReturnLend(self.ctx))):
            for name in _sibling_calls(leaf):
                node = own_siblings.get(name)
                state = (_captured_state(self.ctx, node)
                         if node is not None else None)
                if state is not None:
                    raise self._stateful_callable_error(
                        "this lambda", f"its result is the result of "
                        f"'{name}', which captures {state}",
                        f"the signature of '{name}'", f"Take the lambda as an "
                        f"Fn parameter, or make '{name}' a module function",
                        named, site)
            if leaf.at_call and unrooted_callable_result(self.ctx, leaf.node):
                raise self._unrooted_callable_error(leaf.node, named, owned,
                                                    site)
            where = self._callable_leaf_escape(leaf, params, captured)
            if where is not None:
                raise self._callable_root_error("this lambda's result", where,
                                                named, owned, site)

    def _stateful_callable_error(self, what: str, why: str, whose: str,
                                 fix: str, slot: str,
                                 site: TpyExpr) -> SemanticError:
        return self.ctx.error(
            f"{what} cannot be passed as {slot}: {why}, so {whose} cannot "
            f"promise that the borrow it returns points only into its "
            f"arguments. {fix}", site)

    def _unrooted_callable_error(self, call: TpyExpr, slot: str, owned: str,
                                 site: TpyExpr) -> SemanticError:
        callee = (call.func if isinstance(call, TpyCall)
                  else call.obj if isinstance(call, TpyMethodCall) else None)
        spelled = None if callee is None else (
            expression_spelling(callee) or _temp_root_spelling(callee))
        # A call of a callable value the receiver reaches (`h.cbs[0](q)`)
        # is spelled as written, not as its `__call__`.
        if (isinstance(call, TpyMethodCall) and spelled is not None
                and call.method != "__call__"):
            spelled = f"{spelled}.{call.method}"
        through = f"'{spelled}'" if spelled is not None else "a callable value"
        return self.ctx.error(
            f"this lambda's result comes from a call through {through}, "
            f"whose signature cannot promise it points only into its "
            f"arguments: a borrow returned through {slot} must point into "
            f"its arguments. Pass the lambda to an Fn parameter, or declare "
            f"{owned} to return a copy", site)

    def _callable_root_error(self, what: str, where: str, slot: str,
                             owned: str, site: TpyExpr) -> SemanticError:
        return self.ctx.error(
            f"{what} points into {where}, not into an argument: a borrow "
            f"returned through {slot} must point into its arguments. Take "
            f"the value as a parameter, pass the lambda to an Fn "
            f"parameter, or declare {owned} to return a copy", site)

    def _callable_leaf_escape(self, leaf: Leaf, params: set[str],
                              captured: set[str]) -> str | None:
        """Where a leaf of a `Callable` lambda's borrowed result points
        when that is not one of its arguments (`_check_callable_result_roots`),
        None when it is, or is storage no frame owns. A temporary is the
        deferred temporary check's (`resolve_pending_lambda_borrow_checks`)."""
        kind = leaf.kind
        if kind in (LeafKind.STATIC, LeafKind.NULL, LeafKind.CONSTANT,
                    LeafKind.GLOBAL, LeafKind.TEMPORARY):
            return None
        if kind is LeafKind.PLACE:
            name = leaf.name
            if name in captured:
                return f"'{name}', which it captures"
            if name in params or self.ctx.reads_module_slot(name):
                return None
            return f"'{name}', which is none of its arguments"
        if kind is LeafKind.UNNAMED and leaf.at_call:
            # A resolved callee whose contract names no operand hands back
            # storage none of its operands holds: a module variable's.
            if call_operands(leaf.node) is not None:
                return None
        return "storage none of its arguments holds"

    def _lambda_result_sink(self, expr: TpyLambda, result: TpyType) -> None:
        """The lambda's result as the owning sink of its body, whether the
        result type came from the hint or from the body (a generic slot's
        inference): the same checks a `def`'s return runs."""
        if not self.ctx.slot_step_commits():
            # The result's ownership verdict is the committed slot's.
            return
        # A captured tuple name the body returns at an owning slot is read
        # in place, as a nested def's is.
        body_value = peel_value_wrappers(expr.body)
        boundary = boundary_of(expr, "body")
        take(self.compat, boundary, expr.body, result)
        tuple_target = own_tuple_target(result)
        if (isinstance(body_value, TpyName) and tuple_target is not None
                and body_value.name in expr.captured_names):
            self.compat.check_captured_tuple_read(
                body_value.name, tuple_target, body_value, result,
                TupleSink.RETURN, boundary)
        elif (isinstance(body_value, TpyName) and tuple_target is not None
              and body_value.name in expr.param_names):
            # A returned parameter hands over what its declared type owns.
            self.compat.claim_name_move(body_value, OwnType(tuple_target))
            self.compat.register_sink(body_value, result, TupleSink.RETURN,
                                      per_leaf=True, boundary=boundary)
        else:
            # An owned result is an owning sink whatever the body.
            self.compat.register_owned_result(expr.body, result,
                                              TupleSink.RETURN, boundary)
            self._check_lambda_result_copy(expr, result)

    def _check_lambda_result_copy(self, expr: TpyLambda,
                                  result: TpyType) -> None:
        """A lambda's result of a reference payload -- an `Own` one, or a
        by-value one, which holds its own object as well -- is an owning
        slot of its body: a borrowed body copies into it, as at a
        function's `-> Own[T]` return. A tuple payload is the per-leaf
        checks'."""
        bare = unwrap_readonly(result)
        if isinstance(bare, OwnType):
            slot = bare
        elif (isinstance(result, (RefType, VoidType))
              or bare.is_value_type()):
            return
        elif result_lends(bare):
            # A pointer-form borrow (`T | None`): handed back as a def's.
            return
        else:
            slot = OwnType(bare)
            self.compat.register_sink(expr.body, slot, TupleSink.RETURN,
                                      boundary=boundary_of(expr, "body"))
        if own_tuple_target(slot) is not None:
            return
        self.compat.check_own_lvalue_into_own(slot, expr.body, "return type")

    def lambda_result_form(self, expr: TpyLambda, body_type: TpyType,
                           factory_of: str | None) -> TpyType:
        """What a lambda hands back at an open result slot -- the one fact
        inference, overload candidates and the deferred result check read:
        a body that builds its value (a class used as a callable included)
        is `Own[R]` (just `R` when that is a by-value scalar), one that
        returns a parameter or a part of one is `R`; a body mixing both is
        `Own[R]`, the lent branch copying into it."""
        if isinstance(unwrap_readonly(body_type), OwnType):
            return body_type
        bare = unwrap_readonly(unwrap_ref_type(body_type))
        if bare.is_value_type() or isinstance(bare, (VoidType, NoneType)):
            return body_type
        if factory_of is None and self.compat.borrow_temp_root(expr.body) is None:
            return body_type
        return OwnType(bare)

    def _queue_lambda_borrow_check(self, expr: TpyLambda,
                                   result: TpyType | None,
                                   slot: CallableType | None,
                                   factory_of: str | None,
                                   member: ClassMember | None = None) -> None:
        if result_lends(result):
            self.ctx.pending_lambda_borrow_checks.append(
                LambdaResultCheck(expr, slot, factory_of, member))

    def resolve_pending_closure_sync_checks(self) -> None:
        """Reject a closure at a `Sync` slot whose body may write a capture
        it holds by value (`written_capture`)."""
        pending = self.ctx.pending_closure_sync_checks[:]
        self.ctx.pending_closure_sync_checks.clear()
        seen = IdentitySet()
        for source in pending:
            if source in seen:
                continue
            seen.add(source)
            found = written_capture(self.ctx, source)
            if found is not None:
                raise self.ctx.error(sync_write_message(*found), source)

    def resolve_pending_lambda_borrow_checks(self) -> None:
        """Reject a lambda whose borrow result points into a value its own
        body created: the value dies when the lambda returns, before the
        caller reads the borrow. Only a PROVEN temporary root rejects; the
        by-value result that would make the shape valid is
        BUGS.md#lambda-body-partial-return-checks. A lambda re-analyzed at a
        by-value result since it was queued is judged by its final result."""
        pending = self.ctx.pending_lambda_borrow_checks[:]
        self.ctx.pending_lambda_borrow_checks.clear()
        for check in pending:
            self._resolve_lambda_result_check(check)

    def _resolve_lambda_result_check(self, check: LambdaResultCheck) -> None:
        lam = check.lam
        result = lam.inferred_return_type
        # A borrow now, or at a reference instantiation (an open form):
        # a value the body builds is refused as the def twin's is.
        if not result_lends(result):
            return
        shown = self.compat.shown_type(unwrap_readonly(unwrap_ref_type(result)))
        root = self.compat.borrow_temp_root(lam.body)
        if root is None and check.factory_of is None:
            self._check_lambda_return_leaves(lam, result, shown)
        # A class used as a callable constructs whatever path names it.
        if check.factory_of is not None:
            root = peel_value_wrappers(lam.body)
        if root is None:
            return
        slot = check.slot
        if peel_value_wrappers(lam.body) is root and slot is not None:
            # The whole result is a new value: the def twin's refusal of a
            # temporary at a reference return, naming the owning spelling
            # of the slot.
            built = self.ctx.get_expr_type(root)
            built = (unwrap_readonly(unwrap_own(unwrap_readonly(built)))
                     if built is not None else shown)
            if isinstance(built, OptionalType):
                # The new object, not the nothing the slot also admits.
                built = unwrap_readonly(unwrap_own(built.inner))
            built = self.compat.shown_type(built)
            spelled = _temp_root_spelling(root)
            fi = getattr(root, "resolved_function_info", None)
            what = (f"'{check.factory_of}' builds" if check.factory_of
                    else f"this lambda's result '{spelled}' is"
                    if fi is not None and not fi.is_constructor and spelled
                    else "this lambda builds")
            raise self.ctx.error(fresh_at_borrow_slot(
                f"{what} a new {built}", slot,
                check.member, self.compat.shown_type)
                + " to return it by value", lam)
        what = _temp_root_spelling(root)
        into = f"'{what}', a value" if what else "a value"
        raise self.ctx.error(
            f"Cannot return a borrow of a temporary from this lambda: "
            f"its result points into {into} created in the lambda body, "
            f"which is destroyed when the lambda returns. Use a def "
            f"returning 'Own[{shown}]' instead: "
            f"bind the value "
            f"to a local there and return tpy.copy(...) of the part you "
            f"need", lam)

    def _check_lambda_return_leaves(self, lam: TpyLambda, result: TpyType,
                                    shown: TpyType) -> None:
        """The def twin's return rule over where a borrowing lambda's
        result lives (`ReturnLend`, the reading a def's `return` takes): a
        parameter the lambda holds its own copy of
        (`param_holds_callee_copy`) or a temporary dies when it returns."""
        own_params = {name for name, ptype in zip(lam.param_names,
                                                   lam.inferred_param_types)
                      if param_holds_callee_copy(ptype)}
        form = "reference" if isinstance(result, RefType) else "pointer"
        slot_t = unwrap_readonly(unwrap_ref_type(result))
        if builds_member_wrapper(self.ctx, lam.body, boundary_of(lam, "body"),
                                 slot_t):
            # A member value builds a fresh recursive-alias wrapper the
            # result would point at, as at the def twin's return.
            raise self.ctx.error(
                f"Cannot return a member value as '{shown}' from this "
                f"lambda: it builds a new wrapper, and the returned {form} "
                f"would dangle. Use a def returning 'Own[{shown}]' "
                f"instead", lam)
        for leaf in (leaf for part in self._returned_parts(lam.body)
                     for leaf in leaves(part, ReturnLend(self.ctx),
                                        split=False)):
            if leaf.kind is LeafKind.PLACE and leaf.name in own_params:
                raise self.ctx.error(
                    f"Cannot return parameter '{leaf.name}' (the lambda's "
                    f"own object) as '{shown}'. The returned {form} would "
                    f"dangle. Declare the result 'Own[{shown}]' to return "
                    f"it by value.", lam)
            if leaf.kind is LeafKind.TEMPORARY:
                what = _temp_root_spelling(leaf.node)
                into = f"'{what}', a value" if what else "a value"
                raise self.ctx.error(
                    f"Cannot return a borrow of a temporary from this "
                    f"lambda: its result points into {into} created in the "
                    f"lambda body, which is destroyed when the lambda "
                    f"returns. Use a def returning 'Own[{shown}]' instead",
                    lam)

    def _returned_parts(self, body: TpyExpr) -> list[TpyExpr]:
        """The parts of a closure's result that may hold a borrow, as a
        def's tuple return checks them: each element of a tuple literal
        (nested ones included) whose type is no value, else the body."""
        value = peel_value_wrappers(body)
        if not isinstance(value, TpyTupleLiteral):
            return [body]
        parts: list[TpyExpr] = []
        for item in value.elements:
            t = self.ctx.get_expr_type(item)
            if t is not None and unwrap_readonly(t).is_value_type():
                continue
            parts.extend(self._returned_parts(item))
        return parts

    # --- Class names as callables ---

    def _names_class(self, expr: TpyExpr) -> bool:
        """Whether `expr` names a class a call constructs: a class or enum
        the type-path resolver reaches (`C`, `m.Outer.Inner`). A function,
        module, protocol, variable or type form (`Fn`, `Own`) is not, nor
        is `cls` in a classmethod (`SemanticContext.class_ref`)."""
        return self.ctx.class_ref(expr) is not None

    def _try_class_factory(self, expr: 'TpyName | TpyFieldAccess',
                           hint: SlotHint) -> CallableType | None:
        """A class name at a Callable/Fn slot stands for `lambda *a: C(*a)`
        at the slot's arity, so the slot's parameter types pick the
        constructor overload and its return type types the construction.
        The lambda is kept on the name (`factory_expansion`) and lowered in
        its place. None when the name is not a class."""
        if not self._names_class(expr):
            return None
        open_result = _lambda_open_result(hint)
        if open_result is None:
            return None
        if expr.factory_expansion is not None:
            # Analyzed again: this walk's lambda replaces the last one's.
            self.ctx.forget_factory_lambda(expr.factory_expansion)
        lam = self._class_factory_lambda(expr, len(hint.shape.param_types))
        typ = self._analyze_lambda_with_fn_hint(
            lam, hint, as_class=".".join(name_path(expr) or ()),
            open_result=open_result)
        self.ctx.set_expr_type(lam, typ)
        expr.factory_expansion = lam
        return typ

    @staticmethod
    def _class_factory_lambda(expr: 'TpyName | TpyFieldAccess',
                              arity: int) -> TpyLambda:
        """`lambda *a: C(*a)` for the class `expr` names, unanalyzed: the
        call spells the class as `expr` does, so a dotted path constructs
        through the same type-call route as a written one."""
        pnames = [f"__tpy_fa{i}" for i in range(arity)]
        args: list[TpyExpr] = [TpyName(p, loc=expr.loc) for p in pnames]
        call: TpyExpr
        if isinstance(expr, TpyFieldAccess):
            call = TpyMethodCall(obj=fresh_copy(expr.obj), method=expr.field,
                                 args=args, loc=expr.loc)
        else:
            call = TpyCall(func=TpyName(expr.name, loc=expr.loc),
                           args=args, loc=expr.loc)
        return TpyLambda(param_names=pnames, body=call, loc=expr.loc)

    def _lookup_capture_type(self, name: str) -> 'TpyType | None':
        """Declared type of a lambda-captured outer local (None when the
        binding is not a plain variable -- classified conservatively)."""
        ns = self.ctx.func.current_ns
        binding = ns.lookup(name) if ns else None
        if isinstance(binding, NameBinding) and binding.kind == BindingKind.VARIABLE:
            return binding.type
        return None

    # --- Function references ---

    def _try_resolve_function_ref(
        self, expr: TpyName, slot: SlotHint, *, at_parameter: bool,
    ) -> CallableType | None:
        """Try to resolve a name as a function reference matching an Fn/Callable hint.
        `at_parameter`: the name is a call's argument.

        Returns a concrete Fn/Callable type if a matching function is found,
        None to fall through to normal name analysis.
        """
        hint = slot.shape
        assert isinstance(hint, CallableType)
        # Blocked and missing names fall through to ordinary name analysis.
        if self.ctx.bound_name(expr.name) is None:
            return None
        # The read's reach checks (a def bound in a block it does not
        # outlive, one not bound on every path).
        binding = self.ctx.resolve_name(expr.name, expr)
        infos = self.ctx.function_infos_of_binding(binding)
        if not infos:
            return None
        matched_data = self._match_function_to_hint_data(
            infos, slot, expr.name, expr)
        if matched_data is None:
            return None

        matched, type_args = matched_data.info, matched_data.type_args
        if type_args is not None:
            expr.function_ref_type_args = type_args
        expr.is_function_ref = True
        # A helper a call macro emitted, read as a value: its handle's use,
        # stamped at installation, publishes it as a call does.
        use = getattr(expr, "helper_use", None)
        if use is not None:
            self.ctx.call_expander.publish(use, expr.loc)
        expr.function_ref_info = matched
        if expr.name in self.ctx.func.nested_def_nodes:
            # Frame members have no value form -- reject any
            # value use in a resumable body (Callable AND Fn).
            self.ctx.reject_resumable_nested_def_escape(expr.name, expr)
            # Escape tracking: passing nested def to Callable (type-erased)
            # marks it as escaping. Fn (template) stays inline -- no escape.
            # The committed slot's mark.
            if not hint.is_template and self.ctx.slot_step_commits():
                self.ctx.mark_nested_def_escape(
                    expr.name, at_parameter=at_parameter)
                node = self.ctx.visible_nested_def(expr.name)
                if node is not None:
                    self._check_closure_result_roots(node, hint, expr,
                                                     slot.member)
        if self.ctx.slot_step_commits():
            if type_args is not None:
                # The reference instantiates the generic as a call would:
                # its copy verdicts and composite-leaf refusal are the call's.
                self.ctx.record_own_copy_instantiation(
                    matched.root, dict(zip(matched.root.type_params,
                                           type_args)), at=expr)
            self.compat.warn_callable_upcasts(
                matched_data.fit.upcasts,
                lambda i: self.calls.param_label(matched,
                                                 matched.params[i].name),
                expr, None)
        return self._concrete_fn_type(matched, expr, slot)

    def _concrete_fn_type(
        self, fi: FunctionInfo, expr: TpyName, slot: SlotHint,
    ) -> CallableType:
        """Build a concrete Fn/Callable type from a matched function's signature.

        Fitted to a generic call's callable parameter (`callable_fit_at`),
        the function is not an erased callable: it ranks and infers by its
        own signature (`named_function_type`), at a `Callable` parameter
        too. Elsewhere, when the hint has TypeParamRef, the concrete type
        from the function's actual signature, so that overload resolution
        can infer the outer type params.
        """
        hint = slot.shape
        assert isinstance(hint, CallableType)
        if slot.callable_fit_at(expr).node is expr:
            return self.named_function_type(fi, expr.function_ref_type_args)
        if not contains_type_param(hint):
            return hint
        return self.build_concrete_callable(fi, expr.function_ref_type_args,
                                            hint.is_template)

    def named_function_type(
        self, fi: FunctionInfo, type_args: tuple[TpyType, ...] | None,
    ) -> CallableType:
        """The type a named function `fi` (at `type_args`) has as a generic
        call's callable argument: its own signature as an `Fn`, which a
        callable fit adapts rather than takes exactly."""
        return self.build_concrete_callable(fi, type_args, template=True)

    def build_concrete_callable(
        self, fi: FunctionInfo,
        type_args: tuple[TpyType, ...] | None,
        template: bool,
    ) -> CallableType:
        """`fi`'s own signature (`callable_signature`), optionally
        substituted with `type_args`, as an `Fn` when `template`, else a
        `Callable`.

        Strips Ref from param types. The return is what a call through
        a callable hands back (`callable_return_type`): an `Own` on it
        says the result is fresh, which the callable fit reads, and Ref
        IS preserved so type inference can track reference semantics
        through combinators (e.g. map(identity, pts) infers
        U=Ref[Point] -> val_or_ref<Point>).
        """
        own = fi.callable_signature
        # Stripped before substituting: a type argument `Ref[X]` stays
        # `Ref[X]` at a parameter, as inference reads it.
        signature = self._at_type_args(fi, make_fn_type(
            tuple(unwrap_ref_type(p) for p in own.param_types),
            own.return_type), type_args)
        if template:
            return signature
        return CallableType(signature.param_types, signature.return_type)

    def fit_signature(
        self, fi: FunctionInfo, type_args: tuple[TpyType, ...] | None,
    ) -> CallableType:
        """`fi`'s own signature (`callable_signature`) at `type_args`: the
        one form every callable fit of a named function reads, as a
        `__call__`'s does -- `callable_misfit` sets a parameter's `Ref`
        aside itself."""
        return self._at_type_args(fi, fi.callable_signature, type_args)

    def _at_type_args(
        self, fi: FunctionInfo, signature: CallableType,
        type_args: tuple[TpyType, ...] | None,
    ) -> CallableType:
        """`signature`, an `Fn` of generic `fi`, substituted with
        `type_args`; unchanged for a non-generic `fi` or no `type_args`."""
        if not (fi.is_generic() and type_args):
            return signature
        subst = dict(zip(fi.type_params, type_args))
        return make_fn_type(
            tuple(self.type_ops.substitute_type_params(p, subst)
                  for p in signature.param_types),
            self.type_ops.substitute_type_params(signature.return_type, subst))

    def _match_function_to_hint_data(
        self, func_infos: list[FunctionInfo], slot: SlotHint,
        name: str, err_node: TpyName,
        probing: bool = False,
    ) -> FunctionRefMatch | None:
        """Find a function overload matching the Fn/Callable hint signature
        of `slot`; what the call at hand adds for `err_node`
        (`SlotHint.callable_fit_at`) -- the hint's type parameters it is
        still inferring, the positions it hands each element over at -- is
        read by `callable_misfit`. A function that does not fit is
        refused with its reason, unless `probing` (an overload candidate's
        hint, which another candidate may fit).

        Pure data lookup: returns the `FunctionRefMatch` on a unique match
        (``type_args`` is ``None`` for non-generic matches),
        ``None`` when no overload matches (callers may treat the name as a
        variable instead). Raises ``SemanticError`` on ambiguity or
        generic-rejection -- ``err_node`` provides source location and is
        not otherwise mutated, so this matcher is safe to use during
        speculative overload probing.

        Callers that want the AST mutated (``is_function_ref``,
        ``function_ref_info``, ``function_ref_type_args``) commit those
        themselves after a winning candidate is chosen.
        """
        hint = slot.shape
        assert isinstance(hint, CallableType)
        # The slot's open params (a declaration's `_`, the type params a
        # call still infers) are the positions any type fits at.
        wildcards = slot.open_params
        owning = slot.callable_fit_at(err_node).owning
        hint_params = hint.param_types
        candidates: list[FunctionRefMatch] = []
        misfits: list[tuple[FunctionInfo, CallableFit]] = []
        # Track first generic rejection for diagnostics
        generic_rejection: RefRejection | None = None
        for fi in func_infos:
            if len(fi.params) != len(hint_params):
                continue
            if fi.is_generic():
                generic, rejection = self._infer_generic_ref_type_args(
                    fi, hint, wildcards, owning, probing, slot.member)
                if generic is not None:
                    candidates.append(generic)
                elif rejection is not None and generic_rejection is None:
                    generic_rejection = rejection
                continue
            fi_fit = callable_fit(self.fit_signature(fi, None), hint,
                                  inherits=self.type_ops.inherits_in_cpp,
                                  wildcards=wildcards, owning=owning)
            if fi_fit.misfit is None:
                candidates.append(FunctionRefMatch(fi, None, fi_fit))
            else:
                misfits.append((fi, fi_fit))
        if len(candidates) == 1:
            # A candidate whose signature fits can still be refused (a
            # generator): an overloaded callee picks it by signature, and
            # its commit says why.
            fi, type_args = candidates[0].info, candidates[0].type_args
            if not probing:
                refusal = self.compat.callable_ref_refusal(
                    name, fi, self.fit_signature(fi, type_args), hint,
                    candidates[0].fit, slot.member)
                if refusal is not None:
                    raise self.ctx.error(refusal, err_node)
            return candidates[0]
        if len(candidates) > 1:
            raise self.ctx.error(
                f"Ambiguous function reference: multiple overloads of '{name}' "
                f"match {hint}", err_node)
        # No match -- emit generic rejection diagnostic if we have one. It
        # states the bound's facts alone: another parameter may refuse the
        # reference as well.
        if generic_rejection is not None:
            text, miss = generic_rejection
            raise self.ctx.error(
                text + (self.protocols.readonly_bound_hint(*miss, remedy=False)
                        if miss is not None else ""),
                err_node)
        if probing:
            return None
        for fi, fi_fit in misfits:
            concrete = self._hint_at_callable(hint, fi, wildcards)
            if concrete is not hint:
                refit = callable_fit(self.fit_signature(fi, None), concrete,
                                     inherits=self.type_ops.inherits_in_cpp,
                                     owning=owning)
                if refit.misfit is not None:
                    fi_fit = refit
            refusal = self.compat.callable_ref_refusal(
                name, fi, self.fit_signature(fi, None), concrete, fi_fit,
                slot.member)
            if refusal is not None:
                raise self.ctx.error(refusal, err_node)
        # Return None to fall through (might be a variable, not a function)
        return None

    def _hint_at_callable(self, hint: CallableType, fi: FunctionInfo,
                          wildcards: frozenset[str]) -> CallableType:
        """An open slot `hint` at the type arguments named callable `fi`'s
        own signature binds it to -- the slot the call would instantiate,
        which a refusal names (`Fn[[P], Own[P]]`, not `Fn[[T], Own[T]]`)."""
        if not contains_type_param(hint):
            return hint
        trial = InferenceBindings()
        self.type_ops.match_type_with_inference(
            hint, self.fit_signature(fi, None), trial)
        settle_inferred(trial)
        bound = {n: t for n, t in trial.items()
                 if n in wildcards and isinstance(t, TpyType)
                 and not contains_type_param(t)}
        return (self.type_ops.substitute_types(hint, bound) if bound
                else hint)

    def _infer_generic_ref_type_args(
        self, fi: FunctionInfo, hint: CallableType,
        wildcards: frozenset[str] = frozenset(),
        owning: frozenset[int] = frozenset(),
        probing: bool = False,
        member: ClassMember | None = None,
    ) -> tuple[FunctionRefMatch | None, RefRejection | None]:
        """Try to infer type parameters for a generic function from an
        Fn/Callable hint: positions naming the function's type parameters
        bind them, then the substituted signature must fit the hint
        (`callable_fit`).

        Returns (the match, None) on success,
        (None, rejection) on bound or inference failure or a
        substituted signature only a lambda would convert,
        (None, None) on type mismatch (not a candidate at all).
        """
        own = set(fi.type_params)
        inferred = InferenceBindings()
        for ptype, htype in zip(fi.callable_signature.param_types,
                                hint.param_types):
            if (contains_type_param(ptype, own)
                    and not self.type_ops.match_type_with_inference(ptype, htype, inferred)):
                return None, None
        if (not isinstance(hint.return_type, VoidType)
                and contains_type_param(fi.return_type, own)
                and not self.type_ops.match_type_with_inference(
                    fi.return_type, hint.return_type, inferred)):
            return None, None
        settle_inferred(inferred)
        unresolved = [tp for tp in fi.type_params if tp not in inferred]
        if unresolved:
            return None, RefRejection(
                f"Cannot use '{fi.name}' as function reference: "
                f"cannot infer type parameter(s) {', '.join(unresolved)} "
                f"from {hint}"
            )
        for param_name, bound_arg in inferred.items():
            if param_name in fi.type_param_bounds:
                bound = fi.type_param_bounds[param_name]
                if self.protocols.satisfies_bound(bound_arg, bound, inferred):
                    continue
                shown = self.protocols.substituted_bound(bound, inferred)
                return None, RefRejection(
                    f"Cannot use '{fi.name}' as function reference: "
                    f"inferred type argument {bound_arg} for {param_name} "
                    f"does not satisfy bound '{shown}'", (bound_arg, shown))
        # A still-OPEN type argument has no C++ parameter form at all, so the
        # Fn/Callable value cannot carry a signature.
        for param_name, bound_arg in inferred.items():
            if contains_type_param(bound_arg):
                return None, RefRejection(
                    f"Cannot use '{fi.name}' as function reference with "
                    f"{param_name}={bound_arg}: the type argument is not "
                    f"resolved (use a lambda instead)"
                )
        type_args = tuple(inferred[tp] for tp in fi.type_params)
        signature = self.fit_signature(fi, type_args)
        fit = callable_fit(signature, hint,
                           inherits=self.type_ops.inherits_in_cpp,
                           wildcards=wildcards, owning=owning)
        if fit.misfit is not None:
            if probing:
                return None, None
            refusal = self.compat.callable_ref_refusal(
                fi.name, fi, signature, hint, fit, member)
            return None, (RefRejection(refusal) if refusal is not None
                          else None)
        return FunctionRefMatch(fi, type_args, fit), None


class RefRejection(NamedTuple):
    """Why a generic function does not convert to a callable slot: the
    refusal, and for a type argument missing its bound, (argument, bound)
    for the note on the members filling a `@readonly` requirement without
    the declaration."""
    text: str
    bound_miss: 'tuple[TpyType, TpyType] | None' = None


def _text_spec_error(fields: FormatSpecFields) -> str | None:
    """Why a parsed format spec cannot format text, or None: text takes fill,
    alignment, width, precision and the 's' type; a sign, '#', the '0' flag
    or a numeric presentation type is a number's option."""
    if fields.sign is not None:
        return f"the sign option '{fields.sign}' is a number's option"
    if fields.alt:
        return "the '#' option is a number's option"
    if fields.zero:
        return "the '0' flag is a number's option"
    if fields.type not in ("", "s"):
        return f"'{fields.type}' is a number's presentation type"
    return None


def _jump_nodes(e: TpyExpr) -> 'list[TpyExpr]':
    """The `and` / `or` / `not` nodes a truth test of `e` distributes over
    (`truthy_operands`' path): each a jump, none a value."""
    found: list[TpyExpr] = []
    if isinstance(e, TpyUnaryOp) and e.op == "!":
        found.append(e)
        found.extend(_jump_nodes(e.operand))
    elif isinstance(e, TpyBinOp) and e.op in ("&&", "||"):
        found.append(e)
        found.extend(_jump_nodes(e.left) + _jump_nodes(e.right))
    elif isinstance(e, TpyIfExpr):
        found.extend(_jump_nodes(e.then_expr) + _jump_nodes(e.else_expr))
    return found

