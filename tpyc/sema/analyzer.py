"""
TurboPython Semantic Analyzer

Main orchestrator that wires all components together.
"""

from __future__ import annotations
from dataclasses import replace as dc_replace
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, Callable, Iterator, Optional, Sequence

from .settled import (drop_stranded, merge_settled, publish_settled_types,
                      record_comparisons, record_reads)
from .call_binding import ASSERT_CALL_BINDINGS, check_module_call_bindings
from ..typesys import cell_alias_decl, reexported_alias, contains_hole, keep_anchor, make_iterator, readonly_reason, resolve_int_literals, holds_readonly, peel_slot, owned_leaf_parts, copied_value_type, type_component
from ..typesys import (
    declared_params, param_as_declared,
    TpyType, TypeRegistry, NominalType, AliasRef, UnionType, FinalType, ClassVarType, STR, VoidType,
    NoneType, INT32, unwrap_readonly, unwrap_optional_own, unwrap_send_sync, OwnType, OptionalType, RecordInfo, FieldInfo,
    RecursiveUnionInfo, RecursiveAliasInstanceType,
    FunctionInfo, ParamInfo, MethodSignature, is_any_str_type, BIGINT, FLOAT,
    body_function_info, body_method_info, analyzes_body,
    make_ref, unwrap_ref_type, RefType, TypeParamKind, TypeParamRef, TupleType,
    ReadonlyType, generic_opt_trait_type, open_type_param,
    param_has_mutable_borrow_surface,
    STRING, unwrap_value_own, view_family_of, view_family_result,
    TypeAliasInfo,
    is_void_like_type,
    span_as_const, varargs_is_readonly,
    contains_type_param, contains_type_kind_param,
    BaseInitDuty,
    PendingListType, PendingDictType, PendingSetType, PendingViewType,
    PendingNumType,
)
from ..type_def_registry import ParamPassing, is_span, is_varargs, protocol_mro
from ..identity_map import IdentityMap, IdentitySet
from ..compilation_context import get_current_compiler
from ..module_names import public_module_name
from ..namespace import (BindingKind, Blocked, ConstantDecl, ConstantKind,
                         Namespace, NameBinding)
from ..parse import TpyModule, TpyRecord, TpyFunction, TpyExpr, TpyStmt, TpyVarDecl, is_super_del_call, is_base_init_call, is_init_trivia, init_leading_run_end, ParseError
from ..parse.nodes import ImportRecord, RecordLinkage, defs_in, value_capture_lambdas
from .registration import (
    receiver_self_type, _vararg_span_type, skipped_base_ctor_error,
    skipped_base_init_warning, skipped_base_inits, publish_written_type,
    publish_constant_value,
    DefaultScopeName, body_binding, ref_normalize, default_scope_name,
    default_callee_class, module_function_callee,
)
from ..parse.nodes import (
    TpyStrLiteral, TpyAssign, TpyIf, TpyWhile, TpyForEach,
    TpyFieldAccess, TpyName, TpyCall,
    TpyMethodCall, TpyExprStmt, TpyRaise, TpyTry, TpyMatch, TpyNestedDef, TpyCoerce,
    TpyDelVar, TpyLambda, SourceLocation, expr_contains_self_method_call,
    TpyGeneratorExpression, TpyReturn, TpyNoneLiteral, walk_expr_tree,
    VarLinkage, is_module_declaration, name_path,
)
from ..parse.module_settings import NATIVE_MODULE
from .. import macro_state
from .name_alloc import NameAllocator
from .expressions import _collect_body_name_refs
from ..interop.sema_validators import (
    validate_export_class_dunders, warn_export_class_return_alias,
    warn_export_class_unexposed_dunders,
)

# Deferred-resolution placeholder types. After `LocalTypeDeduction.resolve_all()`
# every resolution sink syncs the final type into the namespace, so a hoisted
# resumable-frame local must never still carry one of these -- if it does, a
# sink was missed (the dual current_scope/current_ns hand-sync, see TODO).
_PENDING_LOCAL_TYPES = (
    PendingListType, PendingDictType, PendingSetType, PendingViewType,
    PendingNumType,
)

def _find_pending_leaf(typ: 'TpyType') -> 'TpyType | None':
    """Return the first Pending* leaf in a (possibly composite) type, else None.

    A Pending* nested inside a composite (`list[Pending]`, `tuple[Pending,...]`)
    is as fatal to codegen as a bare one, so the check recurses through wrapper
    types via `inner_types()`."""
    if isinstance(typ, _PENDING_LOCAL_TYPES):
        return typ
    for inner in typ.inner_types():
        found = _find_pending_leaf(inner)
        if found is not None:
            return found
    return None


def _assert_no_pending_locals(locals_dict: dict, func_name: str) -> None:
    """Guard the resumable-frame hoist against unresolved Pending* locals.

    Catches a missed resolution sink at sema (naming the variable) rather than
    as an opaque `PendingListType should be resolved before codegen` crash.
    """
    for name, typ in locals_dict.items():
        leaf = _find_pending_leaf(typ)
        if leaf is not None:
            raise AssertionError(
                f"Internal error: resumable-frame local '{name}' in '{func_name}' "
                f"still has unresolved type {type(leaf).__name__} after resolve_all; "
                f"a Pending* resolution sink did not sync current_ns"
            )


from ..diagnostics import Scope, Diagnostic, DiagnosticLevel, SemanticError
from .. import qnames
from .iter_loans import enclose_head_roots
from .context import (
    PHASE_NONE, PHASE_BIND_IMPORTS, PHASE_TYPES_SEALED,
    PHASE_REGISTER_SIGNATURES, PHASE_EXPANDED, PHASE_ANALYZE_BODIES,
    PHASE_PHASE2_FIXPOINT,
    SemanticContext, ParkedFunctionState, LoanInfo, OwnSlot,
    CLASS_CONSTANT_CONTEXT, contains_pending_leaf)
from .storage_walk import StorageKey
from . import own_copy
from .type_ops import TypeOperations
from .operators import OperatorResolver
from .compatibility import TypeCompatibility
from .landings import boundary_of
from .capture_copies import CopyReason, closure_noun, warn_closure_captures
from .def_reach import reach_at
from .list_literals import IterableHelper
from .local_deduction import LocalTypeDeduction
from .pending_num import PendingNums
from .protocols import ProtocolChecker, SlotConflict, Vtable, VtableSlot
from ..emitted_members import (
    EmittedMember, MemberKind, RefQualifier, record_emitted_members,
)
from .registration import DefaultStage, TypeRegistrar
from .narrowing import NarrowingTracker
from .expressions import ExpressionAnalyzer
from .calls import CallAnalyzer, filled_default, materialized_default
from .default_judge import DefaultJudge
from .methods import MethodAnalyzer
from .statements import StatementAnalyzer
from .taking_presence import check_presence
from .takings import publish_takings
from .nonlocal_binding import (EnclosingScopeFacts, bind_nonlocals,
                               enter_enclosing_scope)

from ..prescan import ScanResult, local_names_of
from .alias_rebind import finalize_pointer_tuples, global_write_facts
from .operations import OperationRecorder
from ..run_bindings import written_bindings
from .frame_close import decide_frame_close, stamp_close_materials
from .record_traits import derive_record_traits
from ..facts import (Seal, at_seal, current_state, is_published, note_seal, provides,
                     seal_instance, standalone_facts)
from .may_interrupt import stamp_may_interrupt
from ..placement import EMPTY_PLACEMENT
from .loop_frames import resolve_leftover_source_writes, resolve_loop_frame_calls
from ..value_category import origin_shared, peel_coerce, wants_move
from .mutation_propagation import (propagate_mutation_facts, infer_method_const,
                                   const_inferable, resolve_loop_bindings)
from tpyc import modules as builtin_modules
from ..cycle_detection import detect_type_cycles
from ..parse import SourceLocation, is_parser_keyword, walk_body_stmts
from ..type_def_registry import (
    is_str_type, is_str_view_type, enum_info_of,
    protocol_info_of,
)
from ..typesys import (RefType, ProtocolInfo, is_binding, ReadonlyCause, protocol_param_alternatives,
                      C3LinearizationError)
from .macros import check_regular_class_method, promote_macro_types
from .registration import returns_borrow_rooted_at_self
from ..parse.parser import reorder_fields_by_init
from ..parse.resolve_refs import resolve_body_refs
from .desugar_suspensions import desugar_suspension_positions
from .desugar_tuple_unpack import desugar_tuple_literal_unpacks
from .builder_trace import BuilderTraceExpander
from .call_expander import CallExpander
from .function_macros import run_function_macros
from ..symbol_binding import (
    SymbolKind, install_binding, protocol_kind_for,
    is_macro_kind, is_kind, walk_attribute_chain, resolve_definer,
    resolve_type_path,
)


def _is_static_protocol_type(typ: TpyType) -> bool:
    """A static-protocol template parameter type
    (`protocol_param_alternatives`); types are alias-resolved here, so no
    codegen-style resolve step is needed."""
    return protocol_param_alternatives(typ) is not None


def _bare_name_source(expr: TpyExpr) -> 'TpyName | None':
    """Peel a sema coercion wrapper to expose a bare name RHS, else None."""
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    return expr if isinstance(expr, TpyName) else None


def _extract_proto_param_forwarding(
    locals_dict: dict[str, TpyType],
    func_node: TpyFunction,
    write_history: dict[str, list[tuple[TpyType, TpyExpr, TpyStmt]]],
) -> None:
    """Pull hoisted locals that forward to a bare static-protocol param out of
    the frame layout, recording the local->param link on the function.

    `xs = it` (where `it: Iterable[T]`) is a single-assignment compile-time
    alias of the param: only the captured param carries the deduced template
    arg `T_<pname>`, so the local needs no frame field -- every use lowers to
    the param's capture. Reaching here means the body passed flow analysis, so
    a single write also dominates every read. Reassigned (>1 write) or
    non-param-sourced locals stay in `locals_dict` (and are rejected at frame
    emit if protocol-typed).
    """
    param_types = {pname: ptype for pname, ptype in func_node.params}
    forwarded: dict[str, str] = {}
    for lname in list(locals_dict):
        if not _is_static_protocol_type(locals_dict[lname]):
            continue
        writes = write_history.get(lname, [])
        if len(writes) != 1:
            continue
        src = _bare_name_source(writes[0][1])
        if src is None or src.name not in param_types:
            continue
        if not _is_static_protocol_type(param_types[src.name]):
            continue
        forwarded[lname] = src.name
        del locals_dict[lname]
    if forwarded:
        func_node.forwarded_locals = forwarded


def _body_has_raise(stmts: list[TpyStmt], exception_type: str) -> bool:
    """Return True if any path in *stmts* raises the class *exception_type*
    names (qualified, e.g. 'builtins.StopIteration'), by the type form or a
    construction. Called after body analysis, which resolved each raise.
    """
    for stmt in stmts:
        if (isinstance(stmt, TpyRaise)
                and isinstance(stmt.resolved_type, NominalType)
                and stmt.resolved_type.qualified_name() == exception_type):
            return True
        if isinstance(stmt, TpyIf):
            if _body_has_raise(stmt.then_body, exception_type) or _body_has_raise(stmt.else_body, exception_type):
                return True
        elif isinstance(stmt, (TpyWhile, TpyForEach)):
            if _body_has_raise(stmt.body, exception_type) or _body_has_raise(stmt.orelse, exception_type):
                return True
        elif isinstance(stmt, TpyTry):
            if (_body_has_raise(stmt.try_body, exception_type)
                    or _body_has_raise(stmt.else_body, exception_type)
                    or _body_has_raise(stmt.finally_body, exception_type)):
                return True
            for handler in stmt.handlers:
                if _body_has_raise(handler.body, exception_type):
                    return True
        elif isinstance(stmt, TpyMatch):
            for case in stmt.cases:
                if _body_has_raise(case.body, exception_type):
                    return True
    return False


def _slot_declaration(slot: VtableSlot) -> str:
    """A @dynamic declaration as the user wrote it, for a diagnostic."""
    params = "".join(f", {name}: {t}" for name, t in slot.sig.params)
    readonly = "@readonly " if slot.readonly else ""
    return (f"{readonly}'{slot.owner.name}.{slot.name}(self{params}) -> "
            f"{slot.sig.return_type}'")


def _slot_conflict_message(combiner: str, conflict: SlotConflict) -> str:
    return (f"'{combiner}' combines @dynamic declarations of "
            f"'{conflict.first.name}' that disagree in {conflict.aspect}: "
            f"{_slot_declaration(conflict.first)} and "
            f"{_slot_declaration(conflict.second)} -- in the @dynamic "
            f"protocols a class or protocol combines, a method name is one "
            f"slot")


def _member_causes(record_info: RecordInfo,
                   member: EmittedMember) -> frozenset[ReadonlyCause]:
    fi = body_method_info(record_info, member.func)
    return fi.readonly_causes if fi is not None else frozenset()


def _override_writes_nothing(record_info: RecordInfo,
                             func: TpyFunction) -> bool:
    """Whether a call of the override `func` leaves its receiver unwritten
    (the write fact), so declaring it readonly would fill a @readonly slot."""
    fi = body_method_info(record_info, func)
    return fi is not None and fi.receiver_unwritten


def _readonly_remedy(causes: frozenset[ReadonlyCause],
                     pair: bool = False) -> str | None:
    """The edit removing every cause that keeps a readonly form readonly
    (``pair``: a spelled `@auto_readonly` pair's half), or None if one cannot be."""
    if ReadonlyCause.FROZEN in causes or ReadonlyCause.PAIR in causes:
        return None
    drops = ["@pure"] if ReadonlyCause.PURE in causes else []
    if ReadonlyCause.SELF in causes:
        drops.append("'readonly[Self]' from self")
    if pair:
        drops.append("auto_readonly")
    elif ReadonlyCause.SPELLED in causes and ReadonlyCause.DUNDER not in causes:
        # On a dunder, @readonly(False) replaces the spelled @readonly.
        drops.append("@readonly")
    edits = [f"drop {' and '.join(drops)}"] if drops else []
    if ReadonlyCause.DUNDER in causes:
        edits.append("mark it @readonly(False)")
    return " and ".join(edits) or None


class _GenexprTypeSlot:
    """One type stored on a genexpr's function, as the (node, attr) slot the
    ENCLOSING function's pending-type finalization rewrites: a type that comes
    from a container literal of the enclosing function settles only when that
    function ends, after the genexpr's own body is done."""

    def __init__(self, get: 'Callable[[], TpyType]',
                 put: 'Callable[[TpyType], None]') -> None:
        self._get, self._put = get, put

    @property
    def type(self) -> TpyType:
        return self._get()

    @type.setter
    def type(self, resolved: TpyType) -> None:
        self._put(resolved)


def _genexpr_param_slot(func: TpyFunction, fi: 'FunctionInfo | None',
                        index: int) -> _GenexprTypeSlot:
    # The AST param and the registered signature hold the same type and must
    # settle together.
    def put(resolved: TpyType) -> None:
        func.params[index] = (func.params[index][0], resolved)
        if fi is not None:
            fi.params[index].type = unwrap_ref_type(resolved)
    return _GenexprTypeSlot(lambda: func.params[index][1], put)


def _genexpr_yield_slot(func: TpyFunction,
                        fi: 'FunctionInfo | None') -> _GenexprTypeSlot:
    # The return type, on the AST and in the registered signature, follows.
    def put(resolved: TpyType) -> None:
        func.generator_yield_type = resolved
        returned = make_iterator(resolved)
        func.return_type = make_ref(returned)
        if fi is not None:
            fi.return_type = returned
    return _GenexprTypeSlot(lambda: func.generator_yield_type, put)


def _genexpr_local_slot(func: TpyFunction, name: str) -> _GenexprTypeSlot:
    def put(resolved: TpyType) -> None:
        func.generator_locals = [(n, resolved if n == name else t)
                                 for n, t in func.generator_locals]
    return _GenexprTypeSlot(lambda: dict(func.generator_locals)[name], put)


def module_defs(module: TpyModule, *, blocks: bool = False,
                nested: bool = False
                ) -> list[tuple[TpyRecord | None, TpyFunction]]:
    """The module's definitions as listed now, each with its record (None
    for a function), once: every method (a method expansion's clones and
    overload copies included: a macro can edit one copy), then every free
    function; with `blocks`, then the functions its statements define in
    blocks; with `nested`, also every function nested in any of those."""
    return [(record, func) for record, func, _ in
            module_def_sites(module, blocks=blocks, nested=nested)]


def module_def_sites(module: TpyModule, *, blocks: bool = False,
                     nested: bool = False
                     ) -> list[tuple[TpyRecord | None, TpyFunction, str]]:
    """`module_defs`, each def with its lexical owner as a diagnostic spells
    it: its class (an enum by the enum's name), the defs it is nested in,
    dot-separated; "" for a def of the module."""
    out: list[tuple[TpyRecord | None, TpyFunction, str]] = []
    seen: IdentitySet[TpyFunction] = IdentitySet()

    def add(record: TpyRecord | None, func: TpyFunction, owner: str) -> None:
        if func in seen:
            return
        seen.add(func)
        out.append((record, func, owner))
        if nested:
            path = f"{owner}.{func.name}" if owner else func.name
            for inner in defs_in(func.body or []):
                add(None, inner, path)

    for record in module.all_records():
        for method in record.methods:
            add(record, method, record.display_name)
    for func in module.functions:
        add(None, func, "")
    if blocks or nested:
        for func in defs_in(module.top_level_stmts or []):
            add(None, func, "")
    return out


def _has_genexpr(stmts: list[TpyStmt]) -> bool:
    """Whether a generator expression sits in `stmts`, nested defs and
    lambdas included, but not under a generic def (its frame is defined in
    the header with the template)."""
    found = False

    def visit(e: TpyExpr) -> bool:
        nonlocal found
        if isinstance(e, TpyGeneratorExpression):
            found = True
        elif isinstance(e, TpyLambda):
            walk_expr_tree(e.body, visit)
        return not found

    for stmt in stmts:
        if isinstance(stmt, TpyNestedDef):
            if not stmt.func.type_params and _has_genexpr(stmt.func.body or []):
                return True
            continue
        for expr in stmt.exprs():
            walk_expr_tree(expr, visit)
            if found:
                return True
        if any(_has_genexpr(b) for b in stmt.sub_bodies()):
            return True
    return False


def _frame_has_header_genexpr(func: TpyFunction) -> bool:
    if func.type_params or func.body is None:
        return False
    if (func.is_generator or func.is_async) and _has_genexpr(func.body):
        return True
    return any(_frame_has_header_genexpr(n)
               for n in defs_in(func.body))


def module_has_header_genexpr(module: TpyModule) -> bool:
    """Whether a generator expression sits in a body that may be emitted in
    a header -- a method of a non-generic class, or a generator or async
    function -- so its frame's `__next__` goes to `<mod>_inl.hpp`, which the
    compiler must know before the genexpr's function exists."""
    for record, func in module_defs(module):
        if record is None:
            if _frame_has_header_genexpr(func):
                return True
        elif (not record.type_params and not func.type_params
              and func.body is not None and _has_genexpr(func.body)):
            return True
    return False


def _check_no_return_value_in_generator(
    stmts: list[TpyStmt], func_name: str,
    func_loc: SourceLocation | None = None,
    anchor_loc: SourceLocation | None = None,
) -> None:
    """Reject 'return value' inside a generator function body. A `None`
    operand is the canonical bare return (the parser synthesizes it), which
    Python allows in a generator. A def with no line of its own (an
    `ast.function` a macro built) is reported at `anchor_loc`, its class or
    enclosing def: its statements' lines are its quote's, not the file's;
    with no anchor either, at the statement's own line."""
    for stmt in stmts:
        if (isinstance(stmt, TpyReturn)
                and not isinstance(stmt.value, TpyNoneLiteral)):
            raise SemanticError(
                f"Generator function '{func_name}' cannot use 'return' with "
                f"a value",
                (stmt.loc or func_loc) if func_loc is not None
                else anchor_loc or stmt.loc)
        if isinstance(stmt, TpyNestedDef):
            continue
        for body in stmt.sub_bodies():
            _check_no_return_value_in_generator(body, func_name, func_loc,
                                                anchor_loc)


# Rounds of `expand_bodies` before a definition that keeps emitting
# definitions is refused.
_EXPANSION_ROUNDS = 16


def _declares_only(stmt: TpyStmt) -> bool:
    """A module-level statement that runs nothing, a `native_global`
    binding included (its linkage is decided by analyzing it)."""
    return (is_module_declaration(stmt)
            or (isinstance(stmt, TpyVarDecl)
                and stmt.linkage != VarLinkage.DEFAULT))



def _body_name_binding(name: str, head: 'DefaultScopeName') -> NameBinding:
    """The class-body namespace's binding of a name the body binds to
    something no constant initializer reads as a value (`head`): a nested
    class names that class; a field, a method or a native constant is a
    body binding the initializer's reads refuse
    (`SemanticContext.check_constant_read`)."""
    nested = head.nested
    if nested is not None and nested.kind == SymbolKind.RECORD:
        return NameBinding(kind=BindingKind.RECORD, name=name,
                           record_info=nested.info, class_body=head.body)
    if nested is not None and nested.kind == SymbolKind.ENUM:
        return NameBinding(kind=BindingKind.ENUM, name=name,
                           enum_type=nested.info, class_body=head.body)
    return NameBinding(kind=BindingKind.VARIABLE, name=name,
                       class_body=head.body)

def _alias_definer(decl: TypeAliasInfo, source: str) -> str:
    """The module an imported alias's cell names as its definer: the
    declaration's own module by its file name (`source` when the
    declaration is unpublished)."""
    if not is_published(decl, TypeAliasInfo.decl_module):
        return source
    compiler = get_current_compiler()
    declarer = compiler.compiled_module(decl.decl_module) if compiler is not None else None
    return declarer.name if declarer is not None else decl.decl_module


class SemanticAnalyzer:
    """Semantic analyzer for TurboPython."""

    def __init__(self, default_int_type: TpyType = INT32,
                 shared_modules: 'dict[str, object] | None' = None):
        # Create shared context. `shared_modules`, when provided, gives
        # this analyzer's TypeRegistry the workspace-wide ModuleInfo dict
        # owned by the Compiler -- every analyzer in one compilation
        # reads/writes the same dict, so cross-module qname lookups
        # (`get_record_for_type`, recursive-union detection, builder-trace
        # type rendering) see every peer module's contribution. Per-module
        # short-name bindings (records / functions / protocols /
        # type_aliases / enums) stay strictly per-analyzer; only the
        # `modules` surface is shared. None preserves the legacy
        # per-analyzer behavior (used by REPL, tests, ad-hoc callers).
        self.ctx = SemanticContext(
            registry=TypeRegistry(shared_modules=shared_modules),
            global_scope=Scope(),
            default_int_type=default_int_type,
            builtins_ns=Namespace(),
            macro_ns=None,  # Set below
            global_ns=None,  # Set below
        )
        # Chain: global_ns -> macro_ns -> builtins_ns
        self.ctx.macro_ns = Namespace(parent=self.ctx.builtins_ns)
        self.ctx.name_allocator = NameAllocator()
        self.ctx.global_ns = Namespace(parent=self.ctx.macro_ns)
        # `_reaches_generic_recursive_alias`'s answer, for its module.
        self._alias_reach: 'tuple[TpyModule, bool] | None' = None

        # Guards the workspace-wide owning-slot discharge against a second
        # run (the Compiler drives it; `finalize_borrow_checks` covers
        # ad-hoc single-analyzer use).
        self._own_copy_discharged: set[bool] = set()
        self._own_copy_seen: set = set()
        self._own_copy_verdicts: 'own_copy.OwnCopyVerdicts | None' = None

        # Layer 1: No dependencies on other analyzers
        self.type_ops = TypeOperations(self.ctx)
        self.compat = TypeCompatibility(self.ctx)
        self.ctx.read_owns_storage = self.compat.read_owns_storage
        self.ctx.read_gives = self.compat.read_gives
        self.ctx.diag_type = self.compat.diag_type
        self.iterable = IterableHelper(self.ctx)
        self.deduction = LocalTypeDeduction(self.ctx, self.compat)

        # Layer 2: Depends on type_ops
        self.protocols = ProtocolChecker(self.ctx, self.type_ops)
        self.ctx.protocols = self.protocols
        self.registrar = TypeRegistrar(self.ctx, self.type_ops, self.protocols, self.compat)
        self.operators = OperatorResolver(self.ctx, self.type_ops, self.protocols,
                                          self.compat)
        self.ctx.unaryop_result = self.operators.unaryop_result
        write_records = OperationRecorder(self.ctx, self.operators).write_records

        def write_operation_records() -> None:
            # The comparisons' settled types read the records written now.
            nodes = [op.node for op in self.ctx.func.pending_operations]
            write_records()
            record_comparisons(self.ctx, nodes)
        self.ctx.write_operation_records = write_operation_records

        self.pend = PendingNums(self.ctx, self.compat)
        self.compat.pend = self.pend
        self.deduction.pend = self.pend
        self.type_ops.pending_arg_leaves = self.pend.overload_leaves
        self.type_ops.pending_wants_fit = self.pend.wants_fit

        # Wire up compatibility's deferred dependencies
        self.compat.type_ops = self.type_ops
        self.compat.protocols = self.protocols
        self.compat.deduction = self.deduction
        # validate_hashable_container_elem needs Hashable conformance
        self.type_ops.protocols = self.protocols
        self.type_ops.compat = self.compat

        # Narrowing tracker (depends on type_ops, protocols)
        self.narrowing = NarrowingTracker(self.ctx, self.type_ops, self.protocols)
        self.narrowing.pend = self.pend

        # Layer 3: Analyzers ordered by dependencies
        # Cycle: expr <-> calls <-> methods. Break by creating calls/methods
        # first, then expr (which takes them), then setting back-references.
        self.calls = CallAnalyzer(
            self.ctx, self.type_ops, self.protocols, self.compat, self.deduction
        )
        self.methods = MethodAnalyzer(
            self.ctx, self.type_ops, self.protocols, self.compat, self.deduction
        )
        self.calls.analyzer = self
        self.expr = ExpressionAnalyzer(
            self.ctx, self.type_ops, self.operators, self.protocols, self.compat,
            self.narrowing, self.calls, self.methods,
        )
        self.expr.pend = self.pend
        self.calls.pend = self.pend
        self.pend.describe_use = self.expr.describe_pending_use
        # Complete the back-references
        self.calls.expr = self.expr
        self.calls.methods = self.methods
        self.methods.expr = self.expr
        self.methods.calls = self.calls
        self.compat.methods = self.methods

        # stmts and match: one-way deps, passed through constructors
        self.stmts = StatementAnalyzer(
            self.ctx, self.type_ops, self.compat, self.deduction, self.iterable,
            self.protocols, self.narrowing, self.expr,
        )
        self.stmts.pend = self.pend
        self.stmts.store_results = self._store_analysis_results
        self.expr.stmts = self.stmts
        self.compat.init = self.stmts.init
        self.expr.init = self.stmts.init
        self.expr.set_scopes(self.stmts.scopes)
        self.compat.truth = self.expr.truth
        self.registrar.judge = DefaultJudge(self, filled_default,
                                            materialized_default)
        self.type_ops.default_judge = self.registrar.judge
        self.stmts.judge_default = self.registrar.judge_slot

        # Per-function/method pre-scan results (shared with codegen)
        self.function_scan_results: IdentityMap = IdentityMap()
        # Per function: each pointer tuple's form as the lowering decides it
        # (`thir.lower.bindings.ptr_tuple_decision`), shared by the binding
        # planner and the frame layout.
        self.ptr_tuple_decisions: IdentityMap = IdentityMap()
        # Per function: what each generator-object local borrows
        # (FunctionTrackingState.frame_local_roots), for the frame layout.
        self.function_frame_local_roots: IdentityMap = IdentityMap()
        # Per loop statement: what a pass of it binds (shared with sema).
        self.loop_bindings: IdentityMap = self.ctx.loop_bindings
        # Per function: the frame-holding locals some `del` closes. In a
        # plain function they hold their frame in an optional.
        self.function_closed_frames: IdentityMap = IdentityMap()

        # Per-function/method hoisted vars (the scope-escape hoists and a
        # `try`'s predeclarations but a RETURN-tier one)
        self.function_hoisted_vars: IdentityMap = IdentityMap()
        # Per analyzed body, where it places its locals (`tpyc.placement`).
        self.function_placements: IdentityMap = self.ctx.function_placements

        # Per-function/method move-through vars (lvalue alias promoted to rvalue)
        self.function_move_through_vars: IdentityMap = IdentityMap()

        # Per-function locals an escaping closure (nested def or lambda) captures.
        self.function_escaping_captured_locals: IdentityMap = IdentityMap()

        # Per-function locals ever bound to a fresh rvalue. A name absent here
        # is borrow-only: its storage must alias the source, never own a copy.
        self.function_ever_owned_locals: IdentityMap = IdentityMap()

        # Per-function locals an annotation declares readonly (`readonly[T]`,
        # `readonly[T] | None`): const whatever is bound into them.
        self.function_declared_readonly_locals: IdentityMap = IdentityMap()

        # Per-function statement-level borrow bindings (name -> any-const),
        # excluding names also bound by non-statement kinds (with-as, for,
        # match captures). Drives the branch pre-decl pointer (alias) form.
        self.function_stmt_borrow_decls: IdentityMap = IdentityMap()

        # Per-function `global x` declarations (for codegen)
        self.function_global_decls: IdentityMap = IdentityMap()

        # The narrowing each statement leaves for the rest of its list
        self.post_stmt_facts: IdentityMap = IdentityMap()

        # Convenience aliases for public API
        self.registry = self.ctx.registry
        self.global_scope = self.ctx.global_scope
        self.diagnostics = self.ctx.diagnostics

        # Populate builtins_ns with Python builtins (always available without import)
        # These are like CPython's builtins module - int, str, list, len, print, etc.
        self._register_python_builtins()

    # Public API compatibility properties
    @property
    def current_scope(self) -> Optional[Scope]:
        return self.ctx.func.current_scope

    @property
    def current_function(self) -> Optional[TpyFunction]:
        return self.ctx.func.current_function

    @property
    def expr_types(self) -> IdentityMap:
        return self.ctx.expr_types

    @property
    def var_types(self) -> IdentityMap:
        return self.ctx.var_types

    @property
    def imports(self) -> dict:
        return self.ctx.imports

    @property
    def imported_names(self) -> dict:
        return self.ctx.imported_names

    @property
    def global_ns(self):
        return self.ctx.global_ns

    @property
    def builtins_ns(self):
        return self.ctx.builtins_ns

    def _error(self, message: str, node: TpyExpr | TpyStmt | None = None) -> SemanticError:
        """Create a SemanticError with location from a node."""
        return self.ctx.error(message, node)

    def _warning(self, message: str, node: TpyExpr | TpyStmt | TpyRecord | None = None) -> None:
        """Record a warning diagnostic."""
        self.ctx.warning(message, node)

    def _register_python_builtins(self) -> None:
        """Register Python builtins in builtins_ns (always available without import).

        This mirrors CPython's builtins module. Names like int, str, len, print
        are available in every scope without explicit import.
        """
        # The builtin classes come from the builtins module's own table
        # (`_bind_builtin_classes`); `super` is the one builtin it does not
        # define.
        self.ctx.builtins_ns.bind_imported_name("super", "builtins", "super")

        # Python builtin functions -- available without import (like CPython).
        # Registered in both builtins_ns (for sema lookup) and imported_names
        # (for codegen to resolve to the lib/tpy/builtins.py module functions).
        python_builtin_functions = ["len", "repr", "hash", "chr", "ord", "abs",
                                    "min", "max", "pow", "round", "divmod",
                                    "next", "print", "input", "range", "enumerate",
                                    "zip", "isinstance", "iter",
                                    "all", "any", "sum", "sorted",
                                    "bin", "hex", "oct", "reversed",
                                    "map", "filter",
                                    "open", "getattr", "setattr", "delattr", "hasattr"]
        for name in python_builtin_functions:
            self.ctx.builtins_ns.bind_imported_name(name, "builtins", name)
            self.ctx.imported_names[name] = ("builtins", name)

    def _bind_builtin_classes(self) -> None:
        """Bind every class and enum the builtins module defines in
        builtins_ns, as CPython's builtins scope holds them all
        (`KeyboardInterrupt`, `TimeoutError`). The builtins module itself and
        the implicit modules compiled before it see none of them."""
        mi = self.registry.get_module("builtins")
        if mi is None or mi.module_attributes is None:
            return
        ns = self.ctx.builtins_ns
        for name in mi.module_attributes:
            if "." in name or name.startswith("_") or ns.has_local(name):
                continue
            if resolve_type_path(self.registry, "builtins", name) is not None:
                ns.bind_imported_name(name, "builtins", name)

    # The phases (`context.PHASE_*`) are completed in this exact order;
    # out of order raises AssertionError. Completing a sealing one is that
    # fact seal (`facts.Seal.at_phase`).

    def _advance_phase(self, expected_prev: int, completed: int) -> None:
        """Phase-counter guard. `expected_prev` is the phase that must
        have just completed; `completed` is the phase the caller is
        finishing now. Raises AssertionError on out-of-order calls.
        """
        current = self.ctx.completed_phase
        assert current == expected_prev, (
            f"sub-phase ordering violated: expected previous phase "
            f"{expected_prev}, got {current} (trying to complete "
            f"{completed})"
        )
        self.ctx.completed_phase = completed
        seal = Seal.at_phase(completed)
        if seal is not None:
            note_seal(self._seal_name(seal))

    def analyze(self, module: TpyModule, module_name: str = "__main__",
                cpp_module_name: str | None = None) -> None:
        """Analyze a module for semantic correctness.

        Args:
            module: The parsed module AST.
            module_name: Name of this module ("__main__" for entry point).
            cpp_module_name: File-derived structural name used by codegen
                for namespace identity. Defaults to `module_name`; callers
                analyzing an entry-point module should pass the file name
                so `union_wrapper_index.origin` matches what codegen
                compares against. See `bind_imports` for details.

        Note: User module dependencies should be registered in registry.modules
        before calling this method (via register_module).

        Drives the declaration sub-phases, then the body phases as a
        one-module import component -- the same driver the Compiler runs
        per component.
        """
        # With no compiler active (a bare analysis), the providers' solves
        # need a fact scope of their own.
        scope = (standalone_facts() if current_state() is None
                 else nullcontext())
        with scope:
            self.bind_imports(module, module_name, cpp_module_name=cpp_module_name)
            self.register_records_and_protocols(module)
            self.register_signatures(module)
            close_component([(self, module)])
            analyze_component_bodies([(self, module)])

    def check_declared_bounds(self) -> None:
        """Check every type spelled so far against the bounds of the generics
        it names, once every declaration of the analysis layer is registered
        (`TypeOperations.drain_bound_checks`); a later spelling checks at
        once."""
        self.type_ops.drain_bound_checks()

    def _warn_export_class_return_alias(self, module: TpyModule) -> None:
        warn_export_class_return_alias(self.ctx, module)

    def _validate_export_class_dunders(self, module: TpyModule) -> None:
        validate_export_class_dunders(self.ctx, module)

    def _warn_export_class_unexposed_dunders(self, module: TpyModule) -> None:
        warn_export_class_unexposed_dunders(self.ctx, module)

    def bind_imports(self, module: TpyModule, module_name: str = "__main__",
                     cpp_module_name: str | None = None) -> None:
        """Sub-phase 1: set module context, bind imports + bare modules.

        Establishes `ctx.module_name`, `ctx.parser_resolver`, the imports
        dict, star-import registrations, tpy type-alias bindings, and
        bare-module bindings. Macro registries and resolved type refs
        are expected to already be in place (compiler-driven).

        `module_name` is the runtime/`__name__` flavor ("__main__" for
        the entry point). `cpp_module_name` (when given) is the
        file-derived structural name that codegen uses for namespace
        identity -- needed by `_register_union_wrappers` so the
        wrapper-index origin matches what codegen compares against.
        Defaults to `module_name` for non-entry callers that already
        pass the structural name.
        """
        # Set module context
        self.ctx.module_name = module_name
        self.ctx.cpp_module_name = cpp_module_name or module_name
        self._bind_builtin_classes()
        self.ctx.module_cpp_namespace = getattr(module.directives, 'cpp_namespace', None) if hasattr(module, 'directives') else None
        # Stash the module's plugin payload so a @call_macro (which runs during
        # Pass 7 with no module handed to it) can read it via ctx.module_data.
        # Set here -- before any body/top-level analysis -- so it is live for
        # every call-macro expansion in the module.
        self.ctx.macro_data = module.macro_data
        self.ctx.source_lines = module.source_lines
        self.ctx.module_bindings = written_bindings(module)
        self.ctx.module_def_names = frozenset(
            f.name for owner, f in module_defs(module) if owner is None)
        # Builder-trace expansion (phase 7) needs to splice synthesized
        # records/functions into the module while bodies are being analyzed.
        self._module = module
        self.ctx.analyze_genexpr_function = self._analyze_genexpr_function
        self.ctx.finalize_written_type = self._finalize_written_type
        self.ctx.promote_pending_loop_var = self.expr._promote_pending_loop_var
        self._genexpr_enclosing: list = []
        # Module resolver -- consumed by `_infer_field_type_from_default`
        # (same-module record lookup) and the macro post-resolve step in
        # `register_record` (body TypeRefNodes on macro-added methods).
        # See `SemanticContext.parser_resolver` docstring.
        self.ctx.parser_resolver = module.resolver

        # Convert parse warnings to diagnostics
        for warning in module.parse_warnings:
            self.ctx.warning_from_loc(warning.message, warning.loc)
        # Process imports
        self.ctx.imports = module.imports
        self.ctx.user_module_import_lines = module.user_module_imports
        self.ctx.bare_module_imports = module.bare_module_imports
        if module.tpy_star_import:
            self.registrar.register_tpy_star_import()
            self._register_all_tpy_type_aliases()
        # The pairs a named from-import statement binds: beside a star
        # import of the same module they are still named imports.
        named_pairs = {(st.node.from_module, pair) for st in module.run_statements
                       if isinstance(st.node, ImportRecord) and not st.node.star
                       for pair in st.node.names}
        for import_module_name, names in self.ctx.imports.items():
            if isinstance(names, set):
                if module.tpy_star_import and import_module_name == "tpy":
                    continue  # already fully registered above
                # "from X import Y" or "from X import Y as Z"
                # Stored as (original_name, local_name) tuples to support aliases
                star_module = import_module_name in module.star_imports
                for original_name, local_name in names:
                    is_star = star_module and (
                        import_module_name, (original_name, local_name)) not in named_pairs
                    is_user_module = import_module_name in module.user_module_imports
                    # Generic IMPORTED_NAME goes in first so the
                    # kind-specific binding installed by
                    # `_register_user_module_import` (bind_variable /
                    # bind_enum / ...) lands on top for callers that
                    # consult the namespace by kind.
                    self.ctx.imported_names[local_name] = (import_module_name, original_name)
                    self.ctx.global_ns.bind_imported_name(local_name, import_module_name, original_name)

                    if is_star and is_user_module:
                        if not self._register_user_module_import(
                                import_module_name, original_name, local_name,
                                from_star_import=True):
                            # Re-resolve a name absent from this source's
                            # exports against any module that does export
                            # it (typical case: `int32` star-imported via
                            # `from utils import *` where utils itself
                            # re-imports it from tpy). `_bind_star_reexport`
                            # rewrites `imported_names` and the namespace
                            # binding to point at the actual definer.
                            self._bind_star_reexport(
                                import_module_name, original_name, local_name)
                        continue

                    if is_user_module:
                        self._register_user_module_import(import_module_name, original_name, local_name)
                    # Register tpy type aliases from .py stubs (no-op for non-alias names)
                    elif import_module_name == "tpy":
                        self._bind_imported_alias(import_module_name, original_name, local_name)
                        # Re-exported module-level variables from tpy/__init__.py
                        # need explicit promotion to VARIABLE bindings (the implicit
                        # path otherwise leaves them as IMPORTED_NAME, which use
                        # sites reject). Records/functions/factories already resolve
                        # through other machinery -- leave them alone here.
                        self._register_implicit_module_variable(
                            import_module_name, original_name, local_name)
            elif names is None:
                # "import X" for special modules (tpy, typing, etc.)
                alias = module.module_aliases.get(import_module_name)
                self.ctx.global_ns.bind_module(import_module_name, alias)

        # Bind modules for bare `import X` statements (user modules)
        for mod_name in module.bare_module_imports:
            alias = module.module_aliases.get(mod_name)
            self.ctx.global_ns.bind_module(mod_name, alias)

        # Declaration TypeRefNodes were resolved before `analyze()` was
        # called (`Compiler._resolve_module_refs`); body references resolve
        # once more, strictly, on the expanded bodies when the import
        # component closes (`resolve_body_refs`).
        self._advance_phase(PHASE_NONE, PHASE_BIND_IMPORTS)

    def _compute_record_shadow_facts(self, module: TpyModule) -> None:
        """Set `RecordInfo.shadows_local_type` for each record: true when a C++
        member (own or MRO-inherited method/field/property/class-constant, or
        a method variant's generated name) shares a name with a same-module
        record/enum/@dynamic-protocol, so the member shadows that type in
        record scope and local type references inside must render
        fully-qualified. The shadow name is a type's leading C++ component
        (`Outer` for a nested `Outer.Inner`), which is what an unqualified member
        can hijack."""
        registry = self.ctx.registry
        shadow_names: set[str] = set()
        for rec in module.all_records():
            shadow_names.add(rec.name.split(".", 1)[0])
        for en in module.all_enums():
            shadow_names.add(en.name.split(".", 1)[0])
        for proto in module.protocols:
            if proto.is_dynamic:
                shadow_names.add(proto.name.split(".", 1)[0])
        if not shadow_names:
            return
        # A nested type is a member too: `Outer.Inner` hides a module-level
        # `Inner` inside `Outer`'s scope.
        nested: dict[str | None, set[str]] = {}
        for decl in (*module.all_records(), *module.all_enums()):
            owner, sep, leaf = decl.name.rpartition(".")
            owner_ri = registry.get_record(owner) if sep else None
            if owner_ri is not None:
                nested.setdefault(owner_ri.qualified_name(), set()).add(leaf)
        for record in module.all_records():
            ri = registry.get_record(record.name)
            if ri is None:
                continue
            members = registry.class_member_names(ri, nested)
            members.update(fi.variant_cpp_name
                           for owner in (ri, *registry.iter_ancestor_records(ri))
                           for infos in owner.methods.values() for fi in infos
                           if fi.variant_cpp_name is not None)
            ri.shadows_local_type = not members.isdisjoint(shadow_names)

    def register_records_and_protocols(self, module: TpyModule) -> None:
        self._module = module
        # A class macro's fresh names are members the class registers now.
        with self.allocating(now=True):
            self._register_records_and_protocols(module)

    def _register_records_and_protocols(self, module: TpyModule) -> None:
        """Sub-phase 2: enums, records (incl. macro application), then
        protocols, inheritance + value-type validation, recursive-union
        detection, and type-alias registration. Everything declaration-
        level except function signatures.
        """
        # Method-linkage validation (stubs allowed/required per record
        # linkage, @native decorator restrictions) runs here so any
        # base-resolution errors from the resolve phase fire first.
        self._validate_record_method_linkage(module)
        # Resolve imported type aliases in AST type annotations.
        with self.ctx.deferring_trait_checks():
            self._register_module_shapes(module)
            # The `types` seal: every field and base type is final, so the
            # record traits are solved over the whole module, before any
            # generic substitution (the inheritance step's) can ask one.
            derive_record_traits(self._module_record_infos(module), self.ctx,
                                 self._seal_name(Seal.TYPES))
            # The phase point is the solve itself: the seal is recorded, and
            # the module's traits are readable, before the inheritance step.
            self._advance_phase(
                PHASE_BIND_IMPORTS,
                PHASE_TYPES_SEALED,
            )
        self._register_module_inheritance(module)
        self.ctx.drain_after_types()

    def _register_module_shapes(self, module: TpyModule) -> None:
        """`register_records_and_protocols` up to the `types` seal: the
        module's records, enums, protocols and aliases are registered, each
        record's bases classified and its fields final (the inputs of the
        record traits); nothing here asks a trait or substitutes a type
        parameter."""
        # First pass: register all enums then records.  Method expansion
        # (self-flag derivation, wrapping, cloning, validation) runs
        # inside `register_record` after `_apply_class_macros` so macro-
        # added methods flow through the same pipeline as regular ones.
        # Enums are registered first so record field-type resolution
        # (inside `register_record`) can substitute parser-level
        # `NominalType("Color")` placeholders with the registered enum
        # NominalType that carries `_module_qname`.  Records never depend
        # on each other at registration time, and enums are self-
        # contained, so this ordering is safe even for nested enums --
        # nested enum names are already dotted ("Message.Kind") when
        # `register_enum` sees them, so the parent record need not
        # exist in the sema registry yet.
        for enum in module.all_enums():
            self.registrar.register_enum(enum)
        compiler = get_current_compiler()
        if compiler is not None:
            owner = public_module_name(self.ctx.module_name,
                                       self.ctx.module_cpp_namespace) or "__main__"
            compiler.declared_generic_classes.update(
                f"{owner}.{r.name}" for r in module.all_records()
                if r.type_params and r.linkage == RecordLinkage.DEFAULT
                and not r.builtin_type_key)
        for record in module.all_records():
            self.registrar.register_record(record)

        # Populate macro_ns with exports from macro dep modules.
        # Macros have run during register_record, so we know which macro
        # modules were used and can import their dependencies.
        self._populate_macro_deps(module)

        # Promote bare NominalTypes that macros emitted via
        # `types.named(...)` to qname-bearing form now that macro_deps
        # are in ctx.registry.  Macros like `@model` reference types
        # (JsonReader, JsonWriter) that main.py doesn't import
        # explicitly; they land in the registry only after
        # `_populate_macro_deps`, so promotion has to run here rather
        # than inside `register_record`.
        promote_macro_types(self.ctx, module.all_records(), module.functions,
                            function_signatures=False)

        # Register protocols (two phases to allow forward references)
        for protocol in module.protocols:
            self.registrar.register_protocol(protocol)
        # Populate ProtocolInfo.transitive_supertypes (single source of
        # truth for subtype queries) before any record-side closure or
        # subtype-using check reads it.
        for protocol in module.protocols:
            self.registrar.finalize_protocol_closure(protocol)
        for protocol in module.protocols:
            self.registrar.validate_protocol_parents(protocol)

        # The shape step (after all records and protocols are registered, so
        # a base may be defined after its subclass): bases classified, then
        # the Throwable facts the field filter reads, then the fields a
        # subclass `__init__` declares, base first.
        records = list(module.all_records())
        for record in records:
            self.registrar.classify_record_bases(record)
        for record in records:
            self.registrar.check_circular_inheritance(record)
        for record in records:
            self.registrar.classify_throwable(record)
        for record in self.registrar.records_base_first(records):
            self.registrar.infer_init_fields(record)

        # Field and base types rewritten for recursive aliases are inputs of
        # the record traits too.
        self._register_module_aliases(module)

    def _register_module_inheritance(self, module: TpyModule) -> None:
        """`register_records_and_protocols` after the `types` seal: the rules
        that need the MRO or a substitution at type arguments."""
        for protocol in module.protocols:
            self.registrar.validate_dynamic_object_safety(protocol)

        # Validate inheritance relationships. Sets the MRO on each record,
        # from its bases' (base first).
        for record in self.registrar.records_base_first(module.all_records()):
            self.registrar.validate_record_inheritance(record)
        for record in module.all_records():
            self.registrar.fold_movability(record)

        # Re-validate record field types now that protocols are registered AND
        # inheritance is finalized. Optional[@dynamic] / container-element /
        # union-protocol checks rely on protocol_info_of, which only resolves
        # once protocols are in the registry; the Own[Optional[Polymorphic]]
        # check needs implemented_protocols/MRO populated. Runs after
        # inheritance so both prerequisites hold.
        for record in module.all_records():
            self.registrar.validate_record_field_protocols(record)

        # Validate @error_return(E) on methods (ReturnException markers are
        # now set). Queued behind the protocol checks of the classes: queued
        # checks run in the order they were queued.
        for record in module.all_records():
            self.ctx.after_types(
                lambda record=record: self.registrar.validate_method_error_returns(record))

        # Second pass, after all ValueType flags are set: validate ValueType
        # fields (queued like the checks above; a field's ValueType
        # conformance is a protocol query), then drop redundant property
        # mutable clones (a structural record.methods edit, not a validation
        # -- it needs the same settled flags, which is why it lives here and
        # not in register_record).
        for record in module.all_records():
            self.ctx.after_types(
                lambda record=record: self.registrar.validate_value_type_fields(record))
            self.registrar.prune_value_property_clones(record)
        for protocol in module.protocols:
            self.registrar.refuse_readonly_self_requirements(protocol)
        # After the clones are settled and the MRO is resolved: every
        # TPy-bodied method / dunder variant of a set gets its C++ name.
        # A base must be named before its subclasses (they reserve its
        # names): base first within a module (a base may be defined after
        # its subclass), module order across Phase 1.
        for record in self.registrar.records_base_first(module.all_records()):
            self.registrar.name_record_method_variants(record)

        # Compute the member-name/type-name shadow fact now that MRO is
        # populated, every local type is registered and every variant is
        # named -- one source both codegen and THIR read (see
        # RecordInfo.shadows_local_type).
        self._compute_record_shadow_facts(module)

        # Validate default_factory fields conform to Default protocol (reads
        # nocopy through Default conformance).
        self.ctx.after_types(lambda: self._validate_factory_defaults(module))

    def _register_module_aliases(self, module: TpyModule) -> None:
        """The module's type aliases: recursive unions detected, alias
        placeholders in annotations finalized, aliases registered."""
        # Validate that every recursive path in a recursive union alias goes
        # through an indirecting container. Runs here -- after record/protocol
        # registration -- so the field-walk in `validate_recursive_union_paths`
        # can resolve same-module RecordInfo / TypeDef entries for user
        # indirecting records (otherwise we'd false-positive on `class
        # MyBox[T]: _ptr: Ptr[T]; type Bad = Lit | MyBox[Bad]`).
        self._validate_recursive_union_paths(module)

        # Detect mutual recursion cycles and tag recursive union aliases
        self._detect_recursive_unions(module)
        self.ctx.recursive_union_names = module.recursive_union_names
        # An alias body is a written type: formed (`check_type_args`) before
        # the union wrappers, the registry and `isinstance` key on it.
        for name, (typ, loc, type_params, kinds) in list(module.type_aliases.items()):
            formed = keep_anchor(typ, self.type_ops.check_type_args(typ, loc, bounds=False))
            if formed is not typ:
                module.type_aliases[name] = (formed, loc, type_params, kinds)
        self._register_union_wrappers(module)

        # The parser eagerly expands same-module union aliases, so
        # RecursiveAlias | None becomes UnionType(NoneType, member1, member2, ...)
        # instead of OptionalType(NominalType("RecursiveAlias")).
        # Now that recursive aliases are identified, fix up those annotations.
        if module.recursive_union_names:
            self._fix_recursive_optional_annotations(module)

        # Transfer type aliases from parser to sema registry, validating members
        compiler = get_current_compiler()
        display_names = compiler.union_display_names if compiler is not None else None
        for name, entry in module.type_aliases.items():
            typ, loc = entry[0], entry[1]
            is_recursive = name in module.recursive_union_names
            self._validate_type_alias_members(name, typ, loc)
            # The declaration the alias step published (a module's aliases
            # resolve only in a compilation, `resolve_refs`): filled in
            # place, so every holder of it reads the same object.
            info = compiler.own_alias_decl(self.ctx.module_name, name)
            assert info is not None, f"alias '{name}' was not published"
            info.body = typ
            info.is_recursive = is_recursive
            install_binding(
                self.ctx.module_attributes, name,
                SymbolKind.TYPE_ALIAS, info,
            )
            # Register the defining-module's canonical short name for
            # `UnionType.__str__` so diagnostics print "Shape" instead
            # of "Circle | Rect". First write wins via `setdefault` --
            # the defining module's name takes precedence over any
            # import aliasing in downstream modules. Skip generic aliases:
            # their display name is only meaningful parameterized
            # (`Either[int32]`), and keying on the unsubstituted members
            # would mislabel an unrelated concrete union of the same shape.
            if (display_names is not None and not info.type_params
                    and isinstance(typ, UnionType)):
                display_names.setdefault(typ.members, name)
        # Convert the parser's AliasRef placeholders for generic recursive
        # aliases (self-refs in bodies + use sites in annotations) into
        # semantic RecursiveAliasInstanceType nodes, now that the alias
        # registry carries each alias's TypeAliasInfo.
        self._finalize_generic_recursive_aliases(module)

    def _module_record_infos(self, module: TpyModule) -> list[RecordInfo]:
        infos: list[RecordInfo] = []
        seen: IdentitySet[RecordInfo] = IdentitySet()
        for record in module.all_records():
            info = self.ctx.registry.get_record(record.name)
            if info is not None and info not in seen:
                seen.add(info)
                infos.append(info)
        return infos

    def _resumable_function_infos(self, module: TpyModule) -> list['FunctionInfo']:
        """The FunctionInfo of every generator and coroutine `module`
        declares, analyzed or not."""
        out: list[FunctionInfo] = []
        for func in module.functions:
            if func.is_generator or func.is_async:
                fi = body_function_info(self.ctx.registry, func)
                if fi is not None:
                    out.append(fi)
        for info in self._module_record_infos(module):
            for overloads in info.methods.values():
                out.extend(fi for fi in overloads
                           if fi.is_generator or fi.is_async)
        return out

    def _seal_name(self, seal: Seal) -> str:
        return seal_instance(seal, self.ctx.module_name, self.ctx.cpp_module_name)

    def register_signatures(self, module: TpyModule, *,
                            resolve_defaults: bool = True) -> None:
        """Sub-phase 3: register function signatures with @overload
        grouping, normalize FunctionInfo refs (`make_ref` over params /
        returns now that records/protocols/value-type flags are final),
        inject synthetic `__name__` Final[str] for non-private modules.
        `resolve_defaults` False leaves the parameter defaults to an import
        cycle's last finalized member (`TypeRegistrar.resolve_defaults`).
        """
        # A def inside a module-level block is no module-scope name: it is
        # bound by its statement when that runs.
        stmts = module.top_level_stmts or []
        block_defs = frozenset(f.name for f in defs_in(stmts))
        self.ctx.module_bound_names = frozenset(local_names_of(stmts)) - block_defs
        # Second pass: register all functions (with @overload grouping)
        self._register_functions_with_overloads(module.functions, block_defs)

        # Normalize FunctionInfo types: wrap non-value params/returns with Ref[T].
        # Must run after ALL types are registered (records, protocols, value types,
        # AND free functions) so make_ref correctly identifies which types need wrapping.
        self._normalize_function_info_refs()

        # Inject synthetic __name__: Final[str] before registration so it flows
        # through the same path as user-defined Finals (single source of truth).
        # Skip for private submodules (containing "._") that may share their
        # parent's C++ namespace -- they'd cause duplicate __name__ definitions.
        # This applies to both stdlib (tpy._core._types, tpy._builtins._list) and user private
        # submodules (myapp._internal), which is fine since __name__ is rarely
        # needed in submodules compiled to C++.
        module_name = self.ctx.module_name
        is_private_submodule = "._" in module_name
        if not is_private_submodule:
            name_decl = TpyVarDecl(
                name="__name__",
                type=FinalType(STR),
                init=TpyStrLiteral(value=module_name),
            )
            if module.top_level_stmts is None:
                module.top_level_stmts = []
            module.top_level_stmts.insert(0, name_decl)

        # Register top-level variable declarations (globals) here, in
        # sub-phase 3, rather than waiting for body sema. The
        # registration only inspects each TpyVarDecl's name + declared
        # type (no init-expression analysis); doing it now lets peer
        # modules' `from X import VAR` resolve at decl-time, before the
        # import component closes (`close_component`).
        self.registrar.register_globals(module.top_level_stmts)
        self._analyze_constants(module)
        # An import cycle's defaults wait for it to close: they may name a
        # later peer's enum or constant.
        self._defaults_wait_for_close = not resolve_defaults
        if resolve_defaults:
            for stage in DefaultStage:
                self.registrar.resolve_defaults(stage=stage)
        self._module_level_synthetic = (
            name_decl if not is_private_submodule else None)
        self._advance_phase(
            PHASE_TYPES_SEALED,
            PHASE_REGISTER_SIGNATURES,
        )

    # -- close_component steps ---------------------------------------------

    def resolve_waiting_defaults(self, peers: frozenset[str],
                                 stage: DefaultStage) -> None:
        """Judge the `stage` defaults an import cycle left for its close."""
        if self._defaults_wait_for_close:
            self.registrar.resolve_defaults(cycle_peers=peers, stage=stage)

    def close_prerequisites(self, module: TpyModule,
                            peers: frozenset[str]) -> None:
        """Step 1: facts a macro may query, once every member of the
        component (the others are `peers`) has registered its
        declarations."""
        self.protocols.declarations_settled = True
        # ... and typed its constants (`when_declarations_settled`).
        deferred = self.ctx.settled_checks
        self.ctx.settled_checks = []
        for check in deferred:
            check()
        self._check_dynamic_slot_conflicts(module)
        self._check_subprotocol_substitutes(module)
        self.check_declared_bounds()

    @property
    def call_expander(self) -> CallExpander:
        ex = getattr(self, "_call_expander", None)
        if ex is None:
            ex = self._call_expander = self.ctx.call_expander = \
                CallExpander(self)
        return ex

    @property
    def name_allocator(self) -> NameAllocator:
        return self.ctx.name_allocator

    @contextmanager
    def allocating(self, now: bool = False) -> Iterator[None]:
        """`ast.fresh_tmp` draws from this module's allocator meanwhile."""
        token = macro_state.CURRENT.set(self.name_allocator)
        now_token = macro_state.NOW.set(now)
        try:
            yield
        finally:
            macro_state.NOW.reset(now_token)
            macro_state.CURRENT.reset(token)

    def _expand_call_macros_in(self, record: TpyRecord | None,
                               func: TpyFunction) -> None:
        if self._call_macros_active:
            self.call_expander.expand_def(func, record)

    def expand_bodies(self, module: TpyModule) -> None:
        """Step 2: every eager body rewrite, top-level builder first;
        `ast.fresh_tmp` draws from this module's allocator meanwhile."""
        with self.allocating():
            self._call_macros_active = self.call_expander.active(module)
            self.call_expander.emitting = True
            if module.top_level_stmts:
                if self._call_macros_active:
                    self.call_expander.expand_top_level(module.top_level_stmts)
                self._expand_builder_trace_top_level(module.top_level_stmts)
                if self._call_macros_active:
                    self.call_expander.expand_top_level(module.top_level_stmts)
            # One worklist: every definition, written or emitted, gets its
            # function macros, then its builder traces, exactly once; what a
            # round emits is the next round.
            seen: IdentitySet[TpyFunction] = IdentitySet()
            for rounds in range(_EXPANSION_ROUNDS + 1):
                batch = [d for d in module_defs(module) if d[1] not in seen]
                if not batch:
                    break
                if rounds == _EXPANSION_ROUNDS:
                    raise SemanticError(
                        f"macro expansion did not settle after "
                        f"{_EXPANSION_ROUNDS} rounds: an emitted definition "
                        f"keeps emitting definitions", batch[0][1].loc)
                seen.update(func for _, func in batch)
                self._expand_function_macros_in(batch, module)
                for record, func in batch:
                    self._expand_call_macros_in(record, func)
                    self._expand_builder_traces([(record, func)])
                    self._expand_call_macros_in(record, func)
            self.call_expander.emitting = False
            defs = module_defs(module, nested=True)
            desugar_tuple_literal_unpacks(module, [f for _, f in defs])
            # Body type references are decided once, on what the macros
            # left: a line a macro discarded is not checked, one it wrote
            # resolves in its definition's scope.
            if self.ctx.parser_resolver is not None:
                resolve_body_refs(module, self.ctx.parser_resolver,
                                  finalize=self._body_ref_finalizer(module))
            for _, func in defs:
                desugar_suspension_positions(func)
            # Every body-producing pass has run: what macros left is checked
            # and the emitted helpers register.
            self.call_expander.seal()

    def publish_body_facts(self, module: TpyModule) -> None:
        """Step 3: the body facts, decided over the expanded bodies; ends at
        the module's `expanded` seal."""
        sites = module_def_sites(module, nested=True)
        defs = [(record, func) for record, func, _ in sites]
        anchors = self._stamp_nesting(module, sites)
        self.publish_generator_kind(sites)
        self.registrar.decide_generator_dependents(sites, anchors)
        records = module.all_records()
        for record in records:
            self.registrar.check_cleanup_methods(record)
        # A class name bound twice is registered once, by its last
        # definition, which decides the class's facts.
        last = {record.name: record for record in records}
        with at_seal(self._seal_name(Seal.EXPANDED)):
            for record in last.values():
                self._publish_enter_self_borrow(record)
                self._publish_member_order(record)
        self.ctx.publish_header_genexpr(module_has_header_genexpr(module))
        scanned = [func for _, func in defs]
        for record, func in defs:
            if func.is_generator:
                anchor = (anchors[func] if func in anchors
                          else record.loc if record is not None else None)
                _check_no_return_value_in_generator(
                    func.body or [], func.name, func.loc, anchor)
        self._warn_unmodeled_raise_causes(
            [module.top_level_stmts or [],
             *(func.body or [] for func in scanned)])
        # A borrow return rooted in a module global is certified durable
        # while the body that RESEATS that global may only be analyzed
        # afterwards, so the rebind fact is decided here, over every body at
        # once, before the first return is checked.
        self._declared_globals, rebound = global_write_facts(
            func for _, func in module_defs(module, blocks=True))
        self.ctx.publish_rebound_globals(rebound)
        self.ctx.check_constant_heads_not_rebound()
        self._advance_phase(PHASE_REGISTER_SIGNATURES, PHASE_EXPANDED)

    @staticmethod
    def _stamp_nesting(module: TpyModule,
                       sites: list[tuple[TpyRecord | None, TpyFunction, str]],
                       ) -> 'IdentityMap[TpyFunction, SourceLocation | None]':
        """Decide `is_nested_def` from where the expanded tree holds each
        def: one inside a function body or a module-level block statement
        is nested, a module-level or class-level one is not, however a
        macro built it. Returns, for each nested def, where one with no
        line of its own is reported: its nearest enclosing def with a line,
        else that def's class (None at module level)."""
        anchors: IdentityMap[TpyFunction, SourceLocation | None] = IdentityMap()

        def walk(stmts: list[TpyStmt], anchor: SourceLocation | None) -> None:
            for inner in defs_in(stmts):
                anchors[inner] = anchor
                walk(inner.body or [], inner.loc or anchor)

        for record, func in module_defs(module):
            walk(func.body or [],
                 func.loc or (record.loc if record is not None else None))
        walk(module.top_level_stmts or [], None)
        for _, func, _ in sites:
            func.is_nested_def = func in anchors
        return anchors

    def publish_generator_kind(
            self,
            sites: list[tuple[TpyRecord | None, TpyFunction, str]]) -> None:
        """Whether each def of `sites` (`module_def_sites`) is a generator,
        published on the def (`TpyFunction.body_yields`): every FunctionInfo
        registered from it -- a copy included -- reads it there
        (`FunctionInfo.is_generator`)."""
        module = self.ctx.module_name
        with at_seal(self._seal_name(Seal.EXPANDED)):
            for _, func, owner in sites:
                self.registrar.decide_generator(
                    func, module, f"{owner}.{func.name}" if owner else func.name)

    def _warn_unmodeled_raise_causes(
            self, bodies: list[list[TpyStmt]]) -> None:
        """TPy's exception model has no `__cause__` / `__context__`: a `raise
        ... from` cause runs, as under CPython, but nothing records it."""
        def on_stmt(stmt: TpyStmt) -> None:
            if not isinstance(stmt, TpyRaise) or stmt.cause is None:
                return
            if isinstance(stmt.cause, TpyNoneLiteral):
                self.ctx.warning(
                    "context suppression ('raise ... from None') is not "
                    "modeled; TPy does not chain exceptions", stmt)
            else:
                self.ctx.warning(
                    "exception chaining ('raise ... from ...') is not "
                    "modeled: the cause is evaluated but not attached", stmt)
        for body in bodies:
            walk_body_stmts(body, lambda _e: None, on_stmt)

    @provides(RecordInfo.emitted_member_order)
    def _publish_member_order(self, record: TpyRecord) -> None:
        """C++ constructs members in declaration order. A default-linkage
        record whose own final `__init__` has a body takes the order that
        constructor assigns its fields, over the fields as first built, so
        the init list runs in source order; every other record keeps its
        fields order."""
        info = self.ctx.registry.get_record(record.name)
        assert info is not None, record.name
        init = record.init_method
        if (record.linkage != RecordLinkage.DEFAULT or init is None
                or init.body is None or init.is_stub):
            RecordInfo.emitted_member_order.publish(info, list(info.fields))
            return
        built = record.first_built_field_names or ()
        by_name = {f.name: f for f in info.fields}
        first = [by_name[n] for n in built if n in by_name]
        listed = set(built)
        first += [f for f in info.fields if f.name not in listed]
        registry = self.ctx.registry
        # Before the body is analyzed, a name resolves in the module, unless
        # the constructor binds it locally.
        local = local_names_of(init.body, [name for name, _ in init.params])

        def head(name: str) -> NameBinding | Blocked | None:
            if name in local:
                return Blocked(name, init, local)
            return self.ctx.global_ns.lookup(name)

        def initializes(stmt: TpyStmt) -> str | None:
            # A parent-initializer call that builds no C++ base initializes
            # the class's own `message` at that statement.
            if not (isinstance(stmt, TpyExprStmt)
                    and isinstance(stmt.expr, TpyMethodCall)):
                return None
            call = stmt.expr
            found = self.ctx.parent_init_call(info, call, head)
            if found is None:
                return None
            arg = registry.parent_init_message_arg(
                info, found.base, found.args, call.kwargs,
                call.double_star_unpack)
            return qnames.EXCEPTION_MESSAGE_FIELD if arg is not None else None

        RecordInfo.emitted_member_order.publish(
            info, reorder_fields_by_init(init, first, initializes))

    @provides(FunctionInfo.returns_self_borrow)
    def _publish_enter_self_borrow(self, record: TpyRecord) -> None:
        """Every `__enter__` of `record`, on its root (so a generic class's
        instantiations read it): decided over the expanded body; a bodyless
        one lends its receiver's storage as far as anyone knows."""
        info = self.ctx.registry.get_record(record.name)
        if info is None:
            return
        for fi in info.methods.get('__enter__', []):
            if is_published(fi, FunctionInfo.returns_self_borrow):
                continue
            decl = fi.variant_decl
            FunctionInfo.returns_self_borrow.publish(
                fi, returns_borrow_rooted_at_self(decl)
                if decl is not None and decl.body is not None else True)

    def analyze_module_level(self, module: TpyModule) -> None:
        """Step 4: the module's statements."""
        # Populates `global_scope` with names assigned via top-level
        # expressions, including tuple-unpacks (`lo, hi = get_bounds()`)
        # whose types only emerge from analyzing the RHS, so they are in
        # the exports an importer's declarations read.
        if module.top_level_stmts is None:
            module.top_level_stmts = []
        # Module statements cannot yield.
        self.ctx.module_init_function = self.registrar.synthetic_def(
            "__tpy_init", module.top_level_stmts, module=self.ctx.module_name)
        if not module.top_level_stmts:
            # Lowered all the same, with nothing to place.
            self.function_placements[self.ctx.module_init_function] = (
                EMPTY_PLACEMENT)
        else:
            self.ctx.module_top_level_stmts = module.top_level_stmts
            self._analyze_top_level(
                self.ctx.module_init_function, self._declared_globals,
                declaration_only=module.directives.native_module,
                synthetic=self._module_level_synthetic)

    def prepare_bodies(self, module: TpyModule) -> None:
        """Body phase 1: the const-withheld decision."""
        self._decide_const_withheld(module)

    def analyze_body_passes(self, module: TpyModule) -> None:
        """Body phase 2: record method bodies, then free function bodies."""
        for record in module.all_records():
            self._analyze_record_methods(record)
        ex = self.call_expander
        try:
            # A helper a call macro emitted is analyzed (and kept) only
            # once sema has reached a call to it.
            staged: list[TpyFunction] = []
            for func in module.functions:
                if self._skip_body_analysis(func):
                    continue
                if ex.is_staged(func):
                    staged.append(func)
                    continue
                self._analyze_function(func)
            while ready := [f for f in staged if not ex.is_staged(f)]:
                for func in ready:
                    staged.remove(func)
                    self._analyze_function(func)
            if staged:
                dropped = IdentitySet(staged)
                module.functions[:] = [f for f in module.functions
                                       if f not in dropped]
        except SemanticError as e:
            self._note_overload_copy(e)
            raise

    def settle_body_facts(self) -> None:
        """Body phase 3, once every body of the import component is
        analyzed: every callee's return-borrow fact is final, so the yield
        rooting checks and the deferred escapes answer independently of
        definition order -- across the component's modules too."""
        self._settle_yield_root_checks()
        self._settle_head_enclosures()
        self.stmts.scopes.settle_deferred_escapes()

    def _settle_head_enclosures(self) -> None:
        """Record what each `with` target read after its statement borrows
        (`enclose_head_roots`) under its own function state, once every
        callee's return-borrow fact is final."""
        parked_all = self.ctx.deferred_head_enclosures
        self.ctx.deferred_head_enclosures = []
        for parked, value, target_t in parked_all:
            with self.ctx.reenter(parked):
                enclose_head_roots(self.ctx, value, target_t)

    def publish_phase2_facts(self, module: TpyModule) -> None:
        """Sub-phase 5, after the component's mutation-fact propagation and
        the receiver write fact: copy the verdicts onto this module's AST.
        Borrow-check resolution is deferred to a post-pass
        (`finalize_borrow_checks`) that the Compiler runs after every
        component's propagation has completed.
        """
        self._const_value_type_members(module)
        self._check_dynamic_slot_agreement(module)
        self._advance_phase(
            PHASE_ANALYZE_BODIES,
            PHASE_PHASE2_FIXPOINT,
        )
        publish_settled_types(self.ctx, module)
        self._warn_export_class_return_alias(module)
        self._validate_export_class_dunders(module)
        self._warn_export_class_unexposed_dunders(module)

    def discharge_own_copy_verdicts(
        self, seen: 'set | None' = None,
        verdicts: 'own_copy.OwnCopyVerdicts | None' = None,
        records: 'bool | None' = None,
    ) -> None:
        """Answer every owning-slot copy obligation this module instantiates.

        `records` True discharges only the class formations, False only the
        calls, None both: a call of a class's member forms the class only
        where no formation did (`own_copy._owner_class_edge`), so the
        Compiler discharges every module's formations first.

        `Compiler._finalize_workspace` drives this for every module before
        any module's `finalize_borrow_checks`: an obligation recorded in a
        dependency is answered from here, into the compilation's `verdicts`
        table, and the dependency composes its diagnostics from that table
        only once every module has discharged. It passes one workspace-wide
        `seen` set so a generic several modules instantiate at the same args
        is walked once. An analyzer used without a Compiler falls back to its
        own set and table.
        """
        phases = {True, False} if records is None else {records}
        phases -= self._own_copy_discharged
        if not phases:
            return
        self._own_copy_discharged |= phases
        if seen is None:
            seen = self._own_copy_seen
        if verdicts is None:
            verdicts = (self._own_copy_verdicts
                        if self._own_copy_verdicts is not None
                        else own_copy.OwnCopyVerdicts())
        self._own_copy_verdicts = verdicts
        for phase in (True, False):
            if phase not in phases:
                continue
            for edge in self.ctx.own_copy_roots:
                if edge.is_record is phase:
                    own_copy.discharge_edge(self.ctx, self.type_ops, edge,
                                            seen, verdicts)

    def finalize_borrow_checks(self, module: TpyModule) -> None:
        """Emit / suppress deferred borrow warnings using fully-propagated
        cross-module facts, and publish what `module`'s places take. Compiler runs this once per analyzer in a
        third workspace-wide pass after every import component has
        published its Phase 2 facts, guaranteeing that
        `resolve_pending_borrow_checks` reads finalized
        `mutated_params` / `structural_mutated_params` regardless of
        body-sema iteration order.
        """
        self.discharge_own_copy_verdicts()
        self.ctx.apply_own_copy_verdicts(self._own_copy_verdicts)
        self.calls.resolve_pending_borrow_checks()
        self.calls.resolve_pending_argument_copies()
        self.calls.resolve_pending_copy_receiver_calls()
        self.calls.resolve_pending_copied_element_callbacks()
        self.compat.resolve_pending_iter_copy_checks()
        self.calls.resolve_pending_match_subject_checks()
        resolve_loop_frame_calls(self.ctx)
        resolve_leftover_source_writes(self.ctx)
        self.expr.resolve_pending_lambda_borrow_checks()
        self.expr.resolve_pending_closure_sync_checks()
        # Last diagnostic-emitting step for this analyzer, so it is where a
        # body analyzed once per clone collapses back to one report.
        self.ctx.collapse_duplicate_diagnostics()
        if self.ctx.asked_takings is not None:
            check_presence(self.ctx, module)
        publish_takings(self.ctx, module)

    def _normalize_function_info_refs(self) -> None:
        """Apply make_ref to all registered FunctionInfo param/return types.

        Wraps non-value types with RefType so codegen and type inference see
        explicit reference semantics. Called after all types (including value
        type markers) are registered, so make_ref correctly identifies which
        types need wrapping.

        Stamps `originating_module` on every FunctionInfo registered
        in this module's analyzer. Imported peer FIs already carry
        their defining module's stamp, so we skip when set. Opaque
        FIs (builtin / @builtin_decorator stubs) keep
        `originating_module=None` so mutation propagation treats
        them as unowned and skips them.
        """
        current_module = self.ctx.module_name

        for overloads in self.ctx.registry.functions.values():
            for fi in overloads:
                if fi.originating_module is None and not fi.is_builtin_function and not fi.builtin_decorator_key:
                    fi.originating_module = current_module
                ref_normalize(fi)
        for rec in self.ctx.registry.records.values():
            for method_list in rec.methods.values():
                for fi in method_list:
                    if fi.originating_module is None and not fi.is_builtin_function and not fi.builtin_decorator_key:
                        # Method's defining module = the record's defining module,
                        # not the current module. Records that flow in via cross-
                        # module registration carry RecordInfo.module set during
                        # their owning module's sema; trust that when present.
                        fi.originating_module = rec.module or current_module
                    ref_normalize(fi)

    @staticmethod
    def _propagate_mutation_facts(analyzers: 'Sequence[SemanticAnalyzer]') -> None:
        """Run call-graph mutation-fact propagation once over an import
        component: every member's own registry (a genexpr's FunctionInfo is
        registered only there) plus the workspace-shared `registry.modules`
        dict, which also holds every peer's exported FunctionInfos.

        Every member's bodies are analyzed before this runs, so a call into a
        cycle peer reads its facts rather than the conservative leg an
        unanalyzed callee takes. Propagation clears `call_edges` on what it
        processed, and the gate (`call_edges is not None`) excludes those FIs
        from later components' collections -- each call processes only the
        component that just finished body sema.

        The `originating_module` distinction from Phase 6 stays
        (gates body-sema-time fact production); cross-module
        mutating calls propagate facts uniformly through the
        workspace call graph.
        """
        all_fis: list = []
        seen: set[int] = set()

        def _collect_from(reg_or_mod) -> None:
            for overloads in reg_or_mod.functions.values():
                for fi in overloads:
                    if id(fi) in seen:
                        continue
                    if fi.direct_mutated_params is not None and fi.call_edges is not None:
                        seen.add(id(fi))
                        all_fis.append(fi)
            for rec in reg_or_mod.records.values():
                groups = [*rec.methods.values(),
                          *(prop.accessors for prop in rec.properties.values())]
                for method_overloads in groups:
                    for fi in method_overloads:
                        if id(fi) in seen:
                            continue
                        if fi.direct_mutated_params is not None and fi.call_edges is not None:
                            seen.add(id(fi))
                            all_fis.append(fi)

        for analyzer in analyzers:
            _collect_from(analyzer.ctx.registry)
        for mod_info in analyzers[0].ctx.registry.modules.values():
            if not mod_info.is_builtin:
                _collect_from(mod_info)
        propagate_mutation_facts(all_fis)
        infer_method_const(all_fis)

    def _protocol_only_params(self, param_list: list[str]) -> frozenset[int]:
        """The params this body writes only through their structural
        protocol (`FunctionInfo.protocol_only_mutated_params`)."""
        fn = self.ctx.func
        return frozenset(
            i for i, pname in enumerate(param_list)
            if pname in fn.current_mutated_param_names
            and pname not in fn.current_nonprotocol_mutated_param_names)

    def _receiver_deferred_params(self, param_list: list[str]) -> frozenset[int]:
        """The params a receiver call left to Phase 2, for the initial
        estimate only: a reader before Phase 2 (a constructor call's copy of
        the facts, the loop-variable argument check) sees them mutated, since
        the callee's final fact is not known yet. The estimate is still not
        the final fact: writes through calls arrive only with Phase 2."""
        deferred = self.ctx.func.current_receiver_deferred_param_names
        return frozenset(i for i, pname in enumerate(param_list)
                         if pname in deferred)

    def _const_value_type_members(self, module: TpyModule) -> None:
        """A `ValueType` record's members are C++ `const` members by the
        type's declaration: its fields are immutable, so no member writes
        its receiver. Receiver only -- parameters stay as declared -- and
        an emission fact only (`emits_const`, not `declared_readonly`), so
        protocol conformance and acceptance read the declaration as
        before. Members whose receiver keeps its declared access stay as
        they are (`const_inferable`: a constructor, an accessor, the
        mutable clone of an `@auto_readonly` pair, a withheld one
        (`const_withheld`), ...). `is_value_type` is known only
        once the record is registered, after its methods."""
        for record in module.all_records():
            record_info = self.ctx.registry.get_record(record.name)
            if record_info is None or not record_info.is_value_type:
                continue
            for method in record.methods:
                fi = body_method_info(record_info, method)
                if fi is None or not const_inferable(fi):
                    continue
                fi.root.emits_const = True
                method.emits_const = True

    def _decide_const_withheld(self, module: TpyModule) -> None:
        """Decide what a method's declaration fixes before its body is
        analyzed: whether a call of it needs a mutable receiver even when
        Phase 2 proves its body writes nothing of `self`
        (`FunctionInfo.const_withheld`), and which
        parameters its @dynamic slot declares writable
        (`FunctionInfo.slot_written_params`).

        Decided before the bodies are analyzed: Phase 2 reads `const_withheld`
        (a receiver edge into such a method keeps the caller's receiver
        mutable), and `_analyze_record_methods` joins the slot-written
        parameters into the method's direct write facts, so a caller keeps
        its argument mutable.
        """
        for record in module.all_records():
            record_info = self.ctx.registry.get_record(record.name)
            if record_info is None:
                continue
            vtable = self.protocols.record_vtable(record_info)
            for method in record.methods:
                written = self._dynamic_slot_written_params(vtable, method)
                if written:
                    fi = body_method_info(record_info, method)
                    if fi is not None:
                        fi.root.slot_written_params = written
                if method.declared_readonly or method.is_auto_readonly_mutable_clone:
                    continue
                # @readonly(False) is an explicit opt-out -- respect it.
                # A @dynamic override of a slot the protocol declares
                # non-const may be any override through that slot, so a call
                # of it needs a mutable receiver whatever this body writes.
                if (method.readonly_opt_out
                        or self._dynamic_proto_requires_nonconst(vtable, method.name)):
                    fi = body_method_info(record_info, method)
                    if fi is not None:
                        fi.root.const_withheld = True

    @staticmethod
    def _dynamic_slot_written_params(vtable: Vtable,
                                     method: TpyFunction) -> frozenset[int]:
        """The parameters of `method` the @dynamic slot it fills (of the
        record's `vtable`) declares writable: a call of the member
        dispatches through the slot, so it may write them whatever this
        body does. The slot's parameter is not readonly by declaration
        (`declared_param`); the
        override's own type (the slot's, substituted) has a mutable borrow
        surface."""
        slot = vtable.get(method.name)
        if slot is None:
            return frozenset()
        declared = declared_params((t for _, t in slot.sig.params), slot.readonly)
        return frozenset(
            i for i, (d, (_, own_t)) in enumerate(zip(declared, method.params))
            if not d.readonly and param_has_mutable_borrow_surface(own_t))

    @staticmethod
    def _dynamic_proto_requires_nonconst(vtable: Vtable,
                                         method_name: str) -> bool:
        """Whether the @dynamic virtual `method_name` fills (of the record's
        `vtable`) is non-const: the C++ override must match the pure
        virtual, so inference must not make the member const."""
        slot = vtable.get(method_name)
        return slot is not None and not slot.readonly

    def _check_dynamic_slot_conflicts(self, module: TpyModule) -> None:
        """In the @dynamic protocols a protocol or a class combines, a
        method name is one slot: every declaration of it must agree
        (`ProtocolChecker.protocol_slot_conflict` /
        `record_slot_conflict`). Asked of every protocol and every class of
        the module, whether or not anything reads its vtable, once
        `declarations_settled` -- an import-cycle peer's protocol is a
        skeleton before. A plain protocol declares no slot, but the @dynamic
        parents it combines still hold it to one per name."""
        for protocol in module.protocols:
            info = self.ctx.registry.scan_by_short_name(protocol.name)
            if info is None:
                continue
            conflict = self.protocols.protocol_slot_conflict(info)
            if conflict is not None:
                raise SemanticError(_slot_conflict_message(protocol.name, conflict),
                                    protocol.loc)
        for record in module.all_records():
            record_info = self.ctx.registry.get_record(record.name)
            if record_info is None:
                continue
            conflict = self.protocols.record_slot_conflict(record_info)
            if conflict is not None:
                raise SemanticError(_slot_conflict_message(record.name, conflict),
                                    record.loc)

    def _check_subprotocol_substitutes(self, module: TpyModule) -> None:
        """A protocol naming parent protocols must be usable wherever each
        of them is (`ProtocolChecker.subprotocol_conformance_issues`).
        Asked once `declarations_settled`, so an import-cycle peer parent is
        whole, and after the @dynamic slot check, whose message is the more
        specific one for a slot."""
        for protocol in module.protocols:
            info = self.ctx.registry.scan_by_short_name(protocol.name)
            if info is None or not info.parent_protocols:
                continue
            try:
                protocol_mro(info, strict=True)
            except C3LinearizationError as exc:
                raise SemanticError(
                    f"Inconsistent base-class ordering in '{protocol.name}': {exc}",
                    protocol.loc) from exc
            found = self.protocols.subprotocol_conformance_issues(info)
            if found is not None:
                parent, issues = found
                raise SemanticError(
                    f"Protocol '{protocol.name}' does not conform to protocol "
                    f"'{parent}': {'; '.join(issues)}", protocol.loc)

    def _check_dynamic_slot_agreement(self, module: TpyModule) -> None:
        """A method filling a @dynamic slot agrees with it in its str /
        bytes result (`_check_slot_result`) and in its receiver: each
        receiver form it emits must be the form of the @dynamic virtual of
        its name: a form that matches none is a non-virtual sibling, so a
        call through it bypasses dispatch
        (`ProtocolChecker.statically_hidden` assumes a @dynamic member
        dispatches). Reads the members codegen emits
        (`record_emitted_members`) against the virtuals the record's class
        inherits (`ProtocolChecker.record_vtable`), once each method's
        `emits_const` is settled (`_const_value_type_members`)."""
        for record in module.all_records():
            record_info = self.ctx.registry.get_record(record.name)
            if record_info is None:
                continue
            vtable = self.protocols.record_vtable(record_info)
            if not vtable:
                continue
            by_name: dict[str, list[EmittedMember]] = {}
            for member in record_emitted_members(record):
                if (member.kind not in (MemberKind.CTOR, MemberKind.DESTRUCTOR)
                        and not member.func.is_staticmethod
                        and member.func.name in vtable):
                    by_name.setdefault(member.func.name, []).append(member)
            for name, members in by_name.items():
                slot = vtable[name]
                self._check_slot_result(record, members, slot)
                self._check_slot_forms(record, record_info, members, slot)

    @staticmethod
    def _check_slot_result(record: TpyRecord, members: list[EmittedMember],
                           slot: VtableSlot) -> None:
        """A member filling a slot that returns a str / bytes family value
        returns the same member of it (`view_family_result`): the C++
        override returns what the virtual does, so a view would reach its
        callers as one of a destroyed temporary. `String` fills a `str`
        slot, its callers see the `String`. Asked of every class below the
        protocol: conformance checks only the one that names it. A
        structural conformer returns its own view: the adapter converts it.
        A `bytearray` slot is out of it, as for any reference type."""
        expected = view_family_result(slot.sig.return_type)
        if expected is None or not expected.is_value_type():
            return
        family = view_family_of(expected)
        takes_string = expected == STR
        for member in members:
            result = view_family_result(member.func.return_type)
            if (result is None or result == expected
                    or view_family_of(result) is not family
                    or (takes_string and result == STRING)):
                continue
            copied = (": the caller gets a copy, not a view"
                      if result == family.view_type else "")
            fitting = unwrap_value_own(unwrap_ref_type(slot.sig.return_type))
            remedy = f"'-> {fitting}'" + (" or '-> String'" if takes_string else "")
            raise SemanticError(
                f"'{record.name}.{slot.name}' returns "
                f"'{unwrap_ref_type(member.func.return_type)}', but "
                f"'{slot.owner.name}.{slot.name}' returns "
                f"'{unwrap_ref_type(slot.sig.return_type)}'{copied} -- "
                f"write {remedy}", member.func.loc)

    @staticmethod
    def _check_slot_forms(record: TpyRecord, record_info: RecordInfo,
                          members: list[EmittedMember],
                          slot: VtableSlot) -> None:
        name = slot.name
        who = f"'{record.name}.{name}'"
        proto = slot.owner.name
        for member in members:
            if member.ref is not RefQualifier.NONE:
                func = member.func
                spelled = ("auto_own[Self]" if (func.is_auto_own_borrowing_clone
                                                or func.is_auto_own_consuming_clone)
                           else "Own[Self]")
                raise SemanticError(
                    f"{who} takes self as {spelled}, but the '{name}' it "
                    f"fills in @dynamic protocol '{proto}' takes a plain self",
                    member.func.loc)
        # A @readonly slot is filled only by a declaration: an undecorated
        # override that writes nothing (the write fact, which the C++ const
        # never shows) is told to declare it.
        undeclared = [m for m in members
                      if not m.func.declared_readonly
                      and _override_writes_nothing(record_info, m.func)]
        if slot.readonly and undeclared:
            raise SemanticError(
                f"{who} is not declared readonly, but it fills the @readonly "
                f"'{name}' of @dynamic protocol '{proto}' -- mark it "
                f"'@readonly'", undeclared[0].func.loc)
        of_form: dict[bool, EmittedMember] = {}
        for member in members:
            of_form.setdefault(member.readonly, member)
        if of_form.keys() == {slot.readonly}:
            return
        if len(of_form) == 2:
            # A pair, which the user spelled unless it is the one a property
            # getter or a reference dunder always gets. Its other form fills
            # nothing: the name is one slot.
            member = of_form[not slot.readonly]
            causes = _member_causes(record_info, of_form[True])
            if slot.readonly:
                remedy = ("" if ReadonlyCause.PAIR in causes
                          else " -- drop auto_readonly")
                raise SemanticError(
                    f"{who} has a mutable form, but the '{name}' it fills in "
                    f"@dynamic protocol '{proto}' is @readonly{remedy}",
                    member.func.loc)
            edit = _readonly_remedy(causes, pair=True)
            raise SemanticError(
                f"{who} has a readonly form, but the '{name}' it fills in "
                f"@dynamic protocol '{proto}' is not readonly"
                + (f" -- {edit}" if edit else ""),
                member.func.loc)
        if slot.readonly:
            member = of_form[False]
            fi = body_method_info(record_info, member.func)
            what = ("writes self" if fi is not None and fi.self_mutated
                    else "is not readonly")
            raise SemanticError(
                f"{who} {what}, but it fills the @readonly '{name}' of "
                f"@dynamic protocol '{proto}'", member.func.loc)
        source = of_form[True].func
        source_causes = _member_causes(record_info, of_form[True])
        remedy = _readonly_remedy(source_causes)
        raise SemanticError(
            f"{readonly_reason(who, source_causes)}, but the "
            f"'{name}' it fills in @dynamic protocol '{proto}' is not readonly"
            + (f" -- {remedy}" if remedy else ""), source.loc)

    def _validate_factory_defaults(self, module: TpyModule) -> None:
        """Validate that field(default_factory=X) fields have Default-constructible types."""
        default_proto = NominalType("Default", (), is_protocol=True)
        for record in module.all_records():
            for fld in record.fields:
                if not fld.is_factory_default:
                    continue
                if not self.protocols.type_conforms_to_protocol(fld.type, default_proto):
                    raise SemanticError(
                        f"Field '{fld.name}' in '{record.name}' uses "
                        f"default_factory but type '{fld.type}' is not default-constructible",
                        fld.loc or record.loc,
                    )
                # The class the factory builds, whatever it is spelled; a
                # name bound to nothing is the call's own analysis to report
                # (a module function is known by name only here).
                expr = fld.default_expr
                path = (name_path(expr.func) if isinstance(expr, TpyCall)
                        and isinstance(fld.type, NominalType) else None)
                if path is not None:
                    head = default_scope_name(self.ctx, path[0], record.name,
                                              expr.func, expr.loc)
                    made = default_callee_class(path, head)
                    if (head.holder or head.module
                            or module_function_callee(path, head)) and (
                            made is None or made.qualified_name()
                            != fld.type.qualified_name()):
                        raise SemanticError(
                            f"default_factory '{expr.func_name}' does not match "
                            f"field type '{fld.type}'",
                            fld.loc or record.loc,
                        )

    def _resolve_body_params(self, func: TpyFunction) -> list[tuple[str, TpyType]]:
        """Resolve the parameters a body binds, `*args` and `**kwargs`
        appended in call order, and write them back to `func.params` (codegen
        reads the body's parameters there, not the FunctionInfo).

        A callable declared whole-readonly (`@readonly`, `@pure`:
        `declares_whole_readonly`) makes every operand readonly -- each fixed
        parameter, the `*args` elements and the `**kwargs` values -- decided
        here from the declaration alone. An `@auto_readonly` clone's
        parameters already carry the `readonly[...]` the clone gave them.
        """
        readonly_ctx = func.declares_whole_readonly
        resolved_params: list[tuple[str, TpyType]] = []
        for i, (pname, ptype) in enumerate(func.params):
            resolved_ptype = param_as_declared(
                self.type_ops.resolve_type(ptype), readonly_ctx)
            func.params[i] = (pname, make_ref(resolved_ptype))
            resolved_params.append((pname, resolved_ptype))

        # The pack goes before keyword-only params, matching FunctionInfo order.
        if func.vararg_name is not None and func.vararg_type is not None:
            va_type = param_as_declared(_vararg_span_type(
                self.type_ops.resolve_type(func.vararg_type)), readonly_ctx)
            kw_start = func.keyword_only_start
            if kw_start is not None and kw_start < len(func.params):
                func.params.insert(kw_start, (func.vararg_name, make_ref(va_type)))
                resolved_params.insert(kw_start, (func.vararg_name, va_type))
                if func.defaults:
                    func.defaults.insert(kw_start, None)
                func.keyword_only_start = kw_start + 1
            else:
                func.params.append((func.vararg_name, make_ref(va_type)))
                resolved_params.append((func.vararg_name, va_type))
                if func.defaults:
                    func.defaults.append(None)
            # Cleared so a re-analysis does not append it again; codegen
            # still reads vararg_name.
            func.vararg_type = None

        if func.kwarg_name is not None and func.kwarg_type is not None:
            kw_type = param_as_declared(
                self.type_ops.resolve_type(func.kwarg_type), readonly_ctx)
            func.params.append((func.kwarg_name, make_ref(kw_type)))
            resolved_params.append((func.kwarg_name, kw_type))
            if func.defaults:
                func.defaults.append(None)
            func.kwarg_type = None
        return resolved_params

    def _stamp_frame_materials(self, func: TpyFunction, fi: 'FunctionInfo',
                               receiver_type: 'TpyType | None' = None) -> None:
        """Copy Send/Sync frame-classification materials onto the
        FunctionInfo at body-analysis end (sema/frame_traits.py resolves them
        lazily -- awaited sub-frames may belong to later-analyzed bodies).
        Also registers the fi for # tpyc: frame_send/frame_sync validation.
        """
        if not (func.is_generator or func.is_async):
            return
        fi.frame_locals = list(func.generator_locals or [])
        local_names = {name for name, _ in fi.frame_locals}
        fi.frame_loop_var_names = frozenset(
            name for name in self.ctx.func.pending_loop_vars
            if name in local_names
        )
        fi.frame_subframes = list(self.ctx.func.current_awaited_subframes)
        fi.frame_receiver_type = receiver_type
        stamp_close_materials(self.ctx, func, fi)
        if func.loc is not None:
            self.ctx.frame_fact_fns[(func.loc.line, func.name)] = fi

    def _own_payload_exempt(self, payload: TpyType) -> bool:
        """An `Own[payload]` slot the never-consumed warning leaves alone."""
        # Value types: copy == move, no semantic difference
        if payload.is_value_type():
            return True
        # Generic T bounded to ValueType: same as value type
        if self.type_ops.is_value_type_param(payload):
            return True
        # @nocopy types are lifetime-significant: taking Own[T] to
        # consume-by-drop (hand it off and let it drop) is a legitimate
        # ownership use, so don't flag it. The drop lands at the CALLER's
        # scope end, not here: an Own[T] param is a `T&&` borrow, so a
        # callee that doesn't relocate the value never destructs it --
        # relocation (store/forward/return) is the "consume" this check
        # models. That timing matches CPython, where passing a value as an
        # argument likewise doesn't drop it; prompt cleanup is `del`/`with`.
        # (These types CAN be borrowed via a plain param; the suppression
        # is about avoiding false positives on the dispose pattern, not
        # about Own being the only way to pass them.)
        return self.ctx.is_type_nocopy(payload)

    @staticmethod
    def _optional_own_exempt(t: TpyType) -> bool:
        # An `Own[T] | None` slot's None branch has nothing to consume, which
        # makes the flow-sensitive consume intersection unreliable.
        return isinstance(unwrap_readonly(unwrap_send_sync(t)), OptionalType)

    def _warn_unconsumed_owned_tuple(self, func: TpyFunction, pname: str,
                                     tuple_type: TupleType) -> None:
        """An owned-element tuple param is an ownership-transfer param (the
        `std::tuple<...>&&` ABI), so it warns when never consumed just like a
        scalar Own[T]. Once an unpack at its last use has moved its elements
        into locals, or a return has moved one element out, each element is
        a scalar of its own: consuming one consumes that element only, and
        each one dropped warns."""
        consumed = self.ctx.func.current_consumed_own_params
        if OwnSlot(pname) in consumed:
            return
        # A readonly element is never given away, so never consumed.
        owned = [(i, t) for i, t in tuple_type.owned_elements()
                 if self.compat.read_gives(None, ((i,),), t=tuple_type)]
        if not owned:
            return
        targets = {slot.index: local
                   for local, slot in self.ctx.func.own_consume_aliases.items()
                   if slot.param == pname and slot.index is not None}
        if not targets and not any(OwnSlot(pname, i) in consumed
                                   for i, _ in owned):
            # Never taken apart (unpacked into element locals, or an element
            # moved out on its own): the whole tuple is the unit, and a
            # @nocopy element makes consume-by-drop legitimate. An optional
            # element is exempt on its own and never exempts a sibling.
            if any(self.ctx.is_type_nocopy(t) or t.is_value_type() for _, t in owned):
                return
            if all(self._optional_own_exempt(tuple_type.element_types[i])
                   for i, _ in owned):
                return
            self.ctx.warning(
                f"owned tuple param '{pname}' is never consumed "
                f"(not moved out by an unpack, stored, forwarded, or returned)",
                func,
            )
            return
        for i, payload in owned:
            if (OwnSlot(pname, i) in consumed or self._own_payload_exempt(payload)
                    or self._optional_own_exempt(tuple_type.element_types[i])):
                continue
            local = targets.get(i)
            via = (f"unpacked into '{local}', which is not" if local is not None
                   else "not")
            self.ctx.warning(
                f"Own[{payload}] element {i} of tuple param '{pname}' is never "
                f"consumed ({via} stored in a field, forwarded to another "
                f"Own[T], or returned)",
                func,
            )

    def _warn_unconsumed_own_params(self, func: TpyFunction) -> None:
        """Warn when Own[T] params are never consumed (stored, forwarded, or returned)."""
        if func.is_stub:
            return
        # __move__'s source param is the relocating-move source: it is consumed
        # element-wise (drained slot by slot, not stored/forwarded/returned
        # wholesale), so the store/forward/return check would always misfire.
        if func.name == "__move__":
            return
        for pname, ptype in func.params:
            # A capture borrows the enclosing variable: whatever `Own` its
            # type carries was written, and is checked, in the enclosing body.
            if func.is_capture(pname):
                continue
            # Peel the transparent Send/Sync marker so a Send[Own[T]] param is
            # still recognized as an owned param subject to the consume check.
            bare = unwrap_readonly(unwrap_send_sync(ptype))
            # An owned-element tuple param is an ownership-transfer param (the
            # `std::tuple<...>&&` ABI), so it warns when never consumed just
            # like a scalar Own[T] -- unless every owned element is @nocopy
            # (consume-by-drop is legitimate, mirroring the scalar suppression).
            if isinstance(bare, TupleType):
                if func.takes_ownership_of(pname, ptype):
                    self._warn_unconsumed_owned_tuple(func, pname, bare)
                continue
            own = unwrap_optional_own(bare)
            if own is None:
                continue
            if OwnSlot(pname) in self.ctx.func.current_consumed_own_params:
                continue
            if self._optional_own_exempt(ptype):
                continue
            if self._own_payload_exempt(own.wrapped):
                continue
            if not self.compat.read_gives(None, t=own):
                # A holder of a readonly object never gives it away.
                continue
            self.ctx.warning(
                f"Own[{own.wrapped}] param '{pname}' is never consumed "
                f"(not stored in a field, forwarded to another Own[T], or returned)",
                func,
            )
        # Bound coroutines never read after binding are destroyed without
        # running -- CPython's "coroutine was never awaited" RuntimeWarning,
        # surfaced at compile time. Drained per body; a nested def draining
        # its enclosing body's entries can only miss a warning, never
        # produce a false one.
        for lname, decl in self.ctx.func.unread_coro_locals.items():
            self.ctx.warning(
                f"bound coroutine '{lname}' is never consumed (never "
                f"awaited, passed to asyncio.create_task/run, or moved); "
                f"it will be destroyed without running",
                decl,
            )
        self.ctx.func.unread_coro_locals.clear()

    def _collect_generator_locals(
        self, func: TpyFunction, local_ns: Namespace, *, exclude_self: bool,
    ) -> None:
        """Hoist function-level locals into `func.generator_locals` for
        resumable-frame struct generation (locals living across a yield /
        await suspension become frame fields).

        Excludes params, `self` (methods), and `global`-declared names -- a
        global lives in the module slot, so a frame field would shadow it and
        swallow writes -- plus `frame_exempt` bindings, whose storage the
        enclosing construct already owns. Must run after `resolve_all` so
        resolved (not Pending*) types reach the frame fields. Shared by the
        free-function and method paths so the exclusion policy can't drift
        between them.
        """
        param_names = {pname for pname, _ in func.params}
        global_decls = self.ctx.func.global_declarations

        def keep(name: str) -> bool:
            return (name not in param_names and name not in global_decls
                    and not (exclude_self and name == "self"))

        locals_dict: dict[str, 'TpyType'] = {}
        for name, binding in local_ns.all_bindings().items():
            if keep(name) and binding.type is not None and not binding.frame_exempt:
                # The frame FIELD is the local's slot, so it is typed at the
                # declaration: the binding carries what the body walk last
                # stored, which a rebind to a narrower rvalue (a container
                # literal at an `xs: list[T] | None` local) would otherwise
                # impose on the field.
                decl_type = self.ctx.local_decl_type(name)
                locals_dict[name] = binding.type if decl_type is None else decl_type
        for name, entry in self.ctx.func.pending_loop_vars.items():
            if keep(name) and entry.var_type is not None:
                locals_dict[name] = entry.var_type
        if func.is_genexpr:
            # A loop var over a container literal of the ENCLOSING function
            # settles with that function, like the source param it comes from.
            enclosing = self._genexpr_enclosing[-1]
            for name, typ in locals_dict.items():
                if contains_pending_leaf(typ):
                    enclosing.pending_elem_type_fields.append(
                        (_genexpr_local_slot(func, name), "type"))
        else:
            _assert_no_pending_locals(locals_dict, func.name)
        _extract_proto_param_forwarding(
            locals_dict, func, self.ctx.func.write_history)
        func.generator_locals = list(locals_dict.items())

    def _publish_addr_escapes(self, fi: FunctionInfo,
                              param_list: list[str]) -> None:
        """The body's address-escape record, by parameter index, onto `fi`."""
        f = self.ctx.func

        def indices(names: set[str]) -> frozenset[int]:
            return frozenset(i for i, pname in enumerate(param_list)
                             if pname in names)

        fi.addr_escapes_params = indices(f.current_addr_escape_param_names)
        fi.readonly_addr_escapes_params = indices(
            f.current_readonly_addr_escape_param_names)
        fi.foreign_addr_escapes_params = indices(
            f.current_foreign_addr_escape_param_names)

    def _park_yield_root_checks(self) -> None:
        """Park a generator with yield rooting checks for the component-end
        settle; runs after the post-body drain, once frame locals exist."""
        if self.ctx.func.pending_yield_root_checks:
            self.ctx.deferred_yield_root_checks.append(
                ParkedFunctionState(
                    self.ctx.func.current_function, self.ctx.func,
                    self.ctx.func.current_scope, self.ctx.func.current_ns))

    def _settle_yield_root_checks(self) -> None:
        """Run every parked generator's yield rooting checks under its own
        function state, node, scope and namespace: the rooting half asks
        that function's params, scope and frame locals, and a callee's
        `return_borrows_from` -- filled when the CALLEE's body finishes, so
        an earlier check would depend on the source order of the two
        definitions."""
        parked_all = self.ctx.deferred_yield_root_checks
        self.ctx.deferred_yield_root_checks = []
        for parked in parked_all:
            with self.ctx.reenter(parked):
                self.compat.drain_yield_root_checks()

    def _note_signature_formations(
            self, func: TpyFunction,
            params: list[tuple[str, TpyType]]) -> None:
        """The classes the signature names at the body's open type
        parameters are formed by the body's instantiation (`-> Own[Array[
        Box[T], 1]]`): registration checked the types before any body
        records, so their forwards are noted again under this body."""
        types = [t for _, t in params]
        if isinstance(func.return_type, TpyType):
            types.append(func.return_type)
        for t in types:
            if contains_type_param(t):
                self.type_ops.note_class_formations(t, func.loc,
                                                    open_only=True)

    def _analyze_function(self, func: TpyFunction, *,
                          genexpr_source_loans: tuple[tuple[StorageKey, LoanInfo], ...] = (),
                          genexpr_enclosing: 'EnclosingScopeFacts | None' = None,
                          genexpr_scope_owner: 'TpyFunction | None' = None,
                          genexpr_carriers: tuple[object, ...] = (),
                          ) -> None:
        """Analyze a function body."""
        self.ctx.reset_function_tracking()
        self.ctx.func.genexpr_source_loans = genexpr_source_loans
        own_copy_mark = self.ctx.own_copy_mark()

        self.ctx.func.current_function = func
        self.ctx.func.body_root = (self._genexpr_enclosing[-1].body_root
                                   if func.is_genexpr else func)
        if func.is_genexpr:
            # A generator expression in a constant initializer reads as the
            # initializer does.
            self.ctx.func.constant_reads = (
                self._genexpr_enclosing[-1].constant_reads)
            self.ctx.func.default_call_refusal = (
                self._genexpr_enclosing[-1].default_call_refusal)
        # Async def bodies are analyzed normally. The await-expression
        # analyzer (sema/expressions.py:_analyze_await) handles the supported
        # v1 forms (direct call to async def, Task[T], Future[T], structural
        # awaitable) and rejects unsupported shapes with a clear diagnostic.
        # Resolve return type (sets is_protocol for cross-module imports). A
        # genexpr's function has none yet: its yield type is inferred from the
        # element, at the yield.
        if not (func.is_genexpr and func.return_type is None):
            func.return_type = make_ref(self.type_ops.resolve_type(func.return_type))
        # A genexpr's frame is linked to the function it is written in, whose
        # variables a store from its body reaches (`enclosing_function`).
        scope = Scope(parent=self.ctx.global_scope,
                      function_root=func.is_genexpr,
                      outer_function=genexpr_scope_owner)
        self.ctx.func.current_scope = scope

        # A generator expression's frame hangs under the module, still
        # seeing the type parameters where it is written; its own copies of
        # them get no level, so a diagnostic names the generic that binds one.
        local_ns = Namespace(parent=self.ctx.type_param_levels(
            self.ctx.global_ns, *(genexpr_carriers or (func,))))
        self.ctx.func.current_ns = local_ns
        resolved_params = self._resolve_body_params(func)

        # Track consuming method for ownership propagation through fields
        prev_consuming = self.ctx.in_consuming_method
        self.ctx.in_consuming_method = func.is_consuming

        if not func.is_genexpr:
            self._note_signature_formations(func, resolved_params)

        if genexpr_enclosing is not None:
            enter_enclosing_scope(self.ctx, genexpr_enclosing)
            bind_nonlocals(self.ctx, genexpr_enclosing, scope,
                           set(func.genexpr_nonlocals), declare=True)
            self.ctx.func.global_declarations |= set(func.genexpr_globals)

        # Shared core: bind params, prescan, analyze body
        scan = self.stmts._prescan_and_analyze_body(
            func, resolved_params, scope, local_ns,
            nonlocal_params=frozenset(func.genexpr_nonlocals))
        if func.is_genexpr:
            self._hand_up_pending_types()
        self.deduction.resolve_all()
        self.ctx.note_opt_trait_slots(func)
        if func.is_genexpr:
            self._register_genexpr_function(func, resolved_params)

        # Async coros use the same `func.generator_locals` slot as generators;
        # the field-rewrite path in expressions/statements is shared via the
        # in_generator_body flag (the `in_async_coro_body` flag steers only
        # the return-statement rewrite).
        if func.is_generator or func.is_async:
            self._collect_generator_locals(func, local_ns, exclude_self=False)
        if func.is_genexpr and func.generator_locals:
            # A loop var over an enclosing container LITERAL still carries the
            # literal's element type (`tuple[P, IntLiteral]`); the literal's
            # own resolution would give the default int, and a frame field
            # needs the type now.
            func.generator_locals = [
                (n, resolve_int_literals(t, self.ctx.default_int_for_literal))
                for n, t in func.generator_locals]
            for loop in func.genexpr_loops:
                if loop.elem_type is not None:
                    loop.elem_type = resolve_int_literals(
                        loop.elem_type, self.ctx.default_int_for_literal)
        self.compat.drain_deferred_escape_checks()
        self._park_yield_root_checks()

        # Finalize nested def escape analysis
        self._finalize_nested_def_escapes()
        finalize_pointer_tuples(self.ctx, func, nested=False,
                                compat=self.compat)

        # Store Phase 1 local mutation facts (resolved by Phase 2 propagation).
        # Phase 6 (mutual-imports) ownership gate: only mutate body-sema
        # fields on FunctionInfos that originate in this module. The
        # `direct_mutated_params is None` check covers the legacy case
        # (FI not yet body-analyzed); the strict `originating_module ==
        # self.ctx.module_name` check enforces the doc's ownership rule
        # -- declaration-time `_normalize_function_info_refs` stamps
        # `originating_module` on every non-opaque FI, so by the time a
        # body sema reaches this gate, any reachable FI should carry
        # its defining module's name. A None at this point indicates a
        # missing-origin-stamping bug, not a reason to write through.
        func_info = body_function_info(self.ctx.registry, func)
        if (func_info is not None
                and func_info.direct_mutated_params is None
                and func_info.originating_module == self.ctx.module_name):
            self._stamp_frame_materials(func, func_info)
            stamp_may_interrupt(self.ctx, func, func_info)
            param_list = [pname for pname, _ in func.params]
            direct = frozenset(
                i for i, pname in enumerate(param_list)
                if pname in self.ctx.func.current_mutated_param_names
            )
            func_info.direct_mutated_params = direct
            func_info.direct_protocol_only_mutated_params = (
                self._protocol_only_params(param_list))
            func_info.call_edges = list(self.ctx.func.current_call_edges)
            func_info.representational_type_params = frozenset(self.ctx.func.current_representational_params)
            (func_info.own_copy_obligations,
             func_info.own_copy_forwards) = self.ctx.own_copy_drain(own_copy_mark)
            func_info.opt_trait_slots = own_copy.opt_trait_slots(
                func_info.own_copy_obligations)
            # Initial estimate until Phase 2 replaces it with the complete
            # transitive set; read as the callee's facts before then.
            func_info.mutated_params = direct | self._receiver_deferred_params(param_list)
            # Structural mutation facts (append/insert/clear/del/etc.)
            direct_struct = frozenset(
                i for i, pname in enumerate(param_list)
                if pname in self.ctx.func.current_struct_mutated_param_names
            )
            func_info.direct_structural_mutated_params = direct_struct
            func_info.structural_mutated_params = direct_struct
            direct_elem = frozenset(
                i for i, pname in enumerate(param_list)
                if pname in self.ctx.func.current_elem_mutated_param_names
            )
            func_info.direct_elem_mutated_params = direct_elem
            func_info.elem_mutated_params = direct_elem
            # 8b: Return borrow facts -- which params does the return value borrow from?
            func_info.return_borrows_from = frozenset(
                i for i, pname in enumerate(param_list)
                if pname in self.ctx.func.current_returned_param_names
            )
            self._publish_addr_escapes(func_info, param_list)
            # Generator and async functions: the returned frame stores
            # non-value params as T& references (or &ref lambda captures), and
            # str/view params as views of the argument's storage, so the
            # result borrows from those params (the same set registration
            # stamped up front).
            if func.is_generator or func.is_async:
                gen_borrows = TypeRegistrar.generator_borrow_param_indices(
                    [p.type for p in func_info.params])
                if gen_borrows:
                    func_info.return_borrows_from = func_info.return_borrows_from | gen_borrows

        self._warn_unconsumed_own_params(func)
        self._store_analysis_results(func, scan)

        self.ctx.in_consuming_method = prev_consuming
        self.ctx.func.current_function = None
        self.ctx.func.current_scope = None
        self.ctx.func.current_ns = None

    def _analyze_genexpr_function(
            self, func: TpyFunction,
            source_loans: tuple[tuple[str, LoanInfo], ...],
            enclosing: 'EnclosingScopeFacts',
            scope_owner: 'TpyFunction | None',
            replaces: 'TpyFunction | None',
            carriers: tuple[object, ...]) -> None:
        """Analyze a generator expression's function at the expression that
        creates it, in the middle of the enclosing body's analysis, under
        the type parameters of `carriers` (the generics it is written in,
        outermost first). The function an earlier analysis of the
        expression built (`replaces`) is discarded: nothing creates its
        frame.

        The enclosing function's state is set aside whole and put back as
        itself -- the inner analysis starts from a fresh state and never sees
        it, so no snapshot is needed. Every enclosing name the body reads is a
        param of `func`, which is why a module-level scope is the right parent.
        The function joins `module.functions` so the later passes (const
        inference, mutation propagation, frame emission) reach it like any
        other generator; pass 7 skips it, since this is its analysis."""
        if replaces is not None:
            self._discard_genexpr_function(replaces)
        # Final now: no macro reaches a body sema builds; its FunctionInfo,
        # registered at the end of its analysis, reads it off the def.
        # Spelled under the def it is written in, as a nested def is (its
        # own name holds only that def's last name); a module statement's
        # under the module.
        compiler = get_current_compiler()
        outer = self.ctx.func.current_function
        owner = (compiler.def_names.get(outer)
                 if compiler is not None and isinstance(outer, TpyFunction)
                 and outer is not self.ctx.module_init_function else None)
        with at_seal(self._seal_name(Seal.EXPANDED) + ", late-born"):
            self.registrar.decide_generator(
                func, self.ctx.module_name,
                func.name if owner is None else f"{owner[1]}.{func.name}")
        live = self.ctx.func
        self._genexpr_enclosing.append(live)
        in_comprehension = self.ctx.in_comprehension
        cond_depth = self.ctx.cond_operand_depth
        consuming = self.ctx.in_consuming_method
        for_heads = self.ctx.for_head_bodies
        own_copy_from = self.ctx.own_copy_mark()
        self.ctx.in_comprehension = 0
        self.ctx.cond_operand_depth = 0
        # No enclosing `for` head is one of the body's own.
        self.ctx.for_head_bodies = []
        try:
            self._analyze_function(func, genexpr_source_loans=source_loans,
                                   genexpr_enclosing=enclosing,
                                   genexpr_scope_owner=scope_owner,
                                   genexpr_carriers=carriers)
        finally:
            self._genexpr_enclosing.pop()
            live.pending_operations += self.ctx.func.enclosing_operations
            # Its settled records follow its pending facts to the
            # enclosing state, which a trial rolls back.
            merge_settled(live.body_settled, self.ctx.func.body_settled)
            self.ctx.func = live
            self.ctx.in_comprehension = in_comprehension
            self.ctx.cond_operand_depth = cond_depth
            self.ctx.in_consuming_method = consuming
            self.ctx.for_head_bodies = for_heads
            own_copy_to = self.ctx.own_copy_mark()
            self.ctx.own_copy_inner_spans.append(
                ((own_copy_from[0], own_copy_to[0]),
                 (own_copy_from[1], own_copy_to[1])))
        frame_fi = body_function_info(self.ctx.registry, func)
        open_params = self.ctx.body_open_type_params()
        if (frame_fi is not None and open_params
                and self.ctx.slot_step_commits()):
            # The frame's obligations are its own body's; the enclosing
            # body instantiates it at its own open parameters.
            self.ctx.record_own_copy_instantiation(
                frame_fi, {n: TypeParamRef(n) for n in sorted(open_params)},
                inline=True)
        self._module.functions.append(func)

    def _discard_genexpr_function(self, func: TpyFunction) -> None:
        """Drop generator-expression function `func` from the module and
        the tables its analysis entered it in, the enclosing body's
        instantiation of its frame included (`OwnCopyEdge.inline`)."""
        functions = self._module.functions
        functions[:] = [f for f in functions if f is not func]
        frame_fi = body_function_info(self.ctx.registry, func)
        if frame_fi is not None:
            # Cleared in place: the forwards are sliced by index
            # (`own_copy_mark`), so an entry is never removed.
            forwards = self.ctx.own_copy_forwards
            for i, edge in enumerate(forwards):
                if (edge is not None and edge.inline
                        and edge.callee is frame_fi):
                    forwards[i] = None
            # The creation's mutation edges would fold the discarded
            # frame's facts -- unpropagated, as it left the registry --
            # into the enclosing body.
            calls = self.ctx.func.current_call_edges
            calls[:] = [e for e in calls if e.callee_fi is not frame_fi]
            # Replaced, not removed: a trial truncates this list by length.
            bindings = self.ctx.binding_edges
            for i, e in enumerate(bindings):
                if e.callee_fi is frame_fi:
                    bindings[i] = dc_replace(e, bindings={})
            del self.ctx.registry.functions[func.name]
            self.ctx.global_ns.unbind(func.name)
            if self.ctx.module_attributes is not None:
                self.ctx.module_attributes.pop(func.name, None)
        self.function_scan_results.pop(func, None)
        self.function_frame_local_roots.pop(func, None)
        self.function_placements.pop(func, None)
        self.ctx.genexpr_roots.pop(func, None)
        for creations in self.ctx.genexpr_creators.values():
            creations[:] = [g for g in creations if g.func is not func]

    def _hand_up_pending_types(self) -> None:
        """A genexpr's function can read a container literal of the ENCLOSING
        function (its source, a capture), whose Array-vs-list verdict settles
        only when that function's body ends. The nodes recorded as holding
        such a type are finalized there, not at the end of this body -- save
        a node field only this body's own cells decide (a loop target joining
        its bindings), which this body's end finalizes before it drops them."""
        enclosing = self._genexpr_enclosing[-1]
        inner = self.ctx.func
        enclosing.pending_composite_exprs.extend(inner.pending_composite_exprs)
        inner.pending_composite_exprs.clear()
        enclosing.pending_container_exprs.extend(inner.pending_container_exprs)
        inner.pending_container_exprs.clear()
        own: list[tuple[object, str]] = []
        for node, attr in inner.pending_elem_type_fields:
            value = getattr(node, attr)
            values = value if isinstance(value, list) else [value]
            if all(t is None or self.pend.decided_by_own_cells(t)
                   for t in values):
                own.append((node, attr))
            else:
                enclosing.pending_elem_type_fields.append((node, attr))
        inner.pending_elem_type_fields[:] = own

    def _register_genexpr_function(
            self, func: TpyFunction,
            resolved_params: 'list[tuple[str, TpyType]]') -> None:
        """Register a genexpr's function once its body has settled the yield
        type -- the signature a `def` generator declares up front."""
        if func.generator_yield_type is None:
            raise self.ctx.error(
                "generator expression has no element to infer its type from", func)

        # The yield type was read off the element while the body was still
        # open; a loop var's view-vs-owned storage settled after that.
        def settled(t: TpyType) -> TpyType:
            verdict = self.ctx.view_storage_verdict(t)
            return verdict if verdict is not None else t.map_inner_types(settled)
        func.generator_yield_type = self.deduction._deep_resolve_pending(
            settled(func.generator_yield_type))
        func.return_type = make_iterator(func.generator_yield_type)
        body_params = func.params
        func.params = list(resolved_params)
        try:
            # Named by a per-module counter, so the declaration is unique and
            # the FunctionInfo can answer that it is a genexpr's frame.
            self.registrar.register_function(func, unique_declaration=True)
        finally:
            func.params = body_params
        func.return_type = make_ref(func.return_type)
        enclosing = self._genexpr_enclosing[-1]
        fi = body_function_info(self.ctx.registry, func)
        for i, (_, ptype) in enumerate(func.params):
            if contains_pending_leaf(ptype):
                enclosing.pending_elem_type_fields.append(
                    (_genexpr_param_slot(func, fi, i), "type"))
        if contains_pending_leaf(func.generator_yield_type):
            enclosing.pending_elem_type_fields.append(
                (_genexpr_yield_slot(func, fi), "type"))

    def _store_analysis_results(self, func: TpyFunction, scan: ScanResult,
                                *, nested: bool = False) -> None:
        """Store prescan/liveness results for codegen consumption, for a
        top-level body and a nested def alike."""
        self.function_scan_results[func] = scan
        self.function_frame_local_roots[func] = dict(
            self.ctx.func.frame_local_roots)
        deleted: set[str] = set()
        walk_body_stmts(func.body, lambda e: None,
                        lambda s: deleted.update(s.names)
                        if isinstance(s, TpyDelVar) else None)
        closed = deleted & set(self.ctx.func.frame_local_roots)
        if closed:
            self.function_closed_frames[func] = frozenset(closed)
        placement = self.ctx.func.placement
        placement.seal()
        self.function_placements[func] = placement
        # A nested def's branch pre-declarations are placed by the closure
        # lowering and need no slot: only its scope-escape hoists count.
        hoisted = (placement.entry_backed_names() if nested
                   else self.ctx.func.hoisted_vars)
        if hoisted:
            self.function_hoisted_vars[func] = set(hoisted)
        if self.ctx.func.move_through_vars:
            self.function_move_through_vars[func] = self.ctx.func.move_through_vars.copy()
        if self.ctx.func.ever_owned_locals:
            self.function_ever_owned_locals[func] = self.ctx.func.ever_owned_locals.copy()
        declared_ro = frozenset(
            n for n, t in self.ctx.func.authoritative_types.items()
            if holds_readonly(t))
        if declared_ro:
            self.function_declared_readonly_locals[func] = declared_ro
        borrow_decls = {
            name: const
            for name, const in self.ctx.func.stmt_borrow_decls.items()
            if name not in self.ctx.func.nonstmt_bound_names
            or name in self.ctx.func.nonstmt_borrow_bindings
        }
        if borrow_decls:
            self.function_stmt_borrow_decls[func] = borrow_decls
        if self.ctx.func.global_declarations:
            self.function_global_decls[func] = self.ctx.func.global_declarations.copy()
        if nested:
            # A top-level body's are recorded by
            # `_finalize_nested_def_escapes`, which classifies its captures;
            # a nested def holds no def of its own, only lambdas.
            self._record_escaping_captured_locals(
                func, func.body, {p for p, _ in func.params}, set())
        self.post_stmt_facts.update(self.ctx.post_stmt_facts)

    def _finalize_nested_def_escapes(self) -> None:
        """Finalize escape analysis for nested defs after the enclosing function is analyzed."""
        # Outer function's parameter names and types
        outer_params: dict[str, TpyType] = {}
        if self.ctx.func.current_function:
            for pname, ptype in self.ctx.func.current_function.params:
                outer_params[pname] = ptype
        outer_param_names = set(outer_params.keys())
        # Get the enclosing function body for "used after" analysis
        body = self.ctx.func.current_function.body if self.ctx.func.current_function else []
        # Why each escaping def copies a capture it does not move.
        def_reasons: IdentityMap = IdentityMap()
        reached_via = self._escaping_closures(body)
        escaping_locals: set[str] = set()
        nested_defs: list[TpyNestedDef] = []
        walk_body_stmts(body, lambda e: None,
                        lambda s: nested_defs.append(s)
                        if isinstance(s, TpyNestedDef) else None)
        for node in nested_defs:
            if node not in reached_via:
                continue
            name = node.func.name
            via = reached_via[node]
            if via is not None:
                # Carried out by the closure that captures it: the frame
                # member rule its own escape site would apply.
                self.ctx.reject_resumable_nested_def_escape(name, via)
                node.escapes_without_parameter = True
            node.escapes = True
            # Reject nonlocal in escaping closures
            if node.nonlocal_names:
                nl_list = ", ".join(f"'{n}'" for n in sorted(node.nonlocal_names))
                why = ("the closure is returned or stored" if via is None
                       else f"{closure_noun(via)} escapes and captures it,"
                            f" so it escapes too")
                self.ctx.emit_error(
                    f"nonlocal {nl_list} in escaping closure '{name}' is not supported"
                    f" ({why}; use a class instead)",
                    node)
            # Collect names referenced after the nested def for move analysis
            names_used_after = self._names_used_after(body, node)
            copy_reasons = def_reasons.setdefault(node, {})
            captured_defs = self.ctx.func.closure_captured_defs.get(node) or {}
            # Per-capture analysis: determine ref vs value vs move capture mode
            for cap_name in node.captured_names:
                if cap_name in captured_defs:
                    # A sibling closure is a local object like any other.
                    self._move_or_copy(node, cap_name, names_used_after,
                                       copy_reasons)
                    continue
                if cap_name == "self" and self.ctx.receiver_self_in_scope():
                    # The receiver is captured as `this` -- an alias,
                    # neither copied nor moved, so the copy/move buckets
                    # and their warnings do not apply. The receiver-
                    # lifetime residual is tracked in BUGS.md.
                    continue
                cap_type = self.ctx.func.current_scope.bound_type(cap_name) if self.ctx.func.current_scope else None
                if cap_type is None:
                    continue
                # A parameter owns only what an `Own` marker in its type
                # hands it (a tuple's `Own` elements included).
                borrowed = (cap_name in outer_param_names
                            and not owned_leaf_parts(cap_type))
                # A holder of a readonly object never gives it away: the
                # closure copies it (`_move_or_copy`), which a @nocopy one
                # has not. A local's type carries no `Own` markers: every
                # leaf it holds is asked; a parameter's owned leaves.
                kept = sorted(self.compat.kept_leaves(
                    cap_type, owned_leaf_parts(cap_type)
                    if cap_name in outer_param_names else None))
                gives = borrowed or not kept
                if not gives and self._nocopy_readonly_capture(
                        node, cap_name, cap_type, kept):
                    # Refused: no copy is made, so none is warned.
                    copy_reasons[cap_name] = CopyReason.REFUSED
                    continue
                raw_type = unwrap_readonly(unwrap_send_sync(cap_type))
                is_own_param = isinstance(raw_type, OwnType)
                if isinstance(raw_type, OwnType):
                    raw_type = raw_type.wrapped
                check_type = raw_type.inner if isinstance(raw_type, OptionalType) else raw_type
                if cap_name in outer_param_names:
                    # Reject str/StrView parameter captures (string_view dangles)
                    if is_str_type(check_type) or is_str_view_type(check_type):
                        self.ctx.emit_error(
                            f"Escaping closure '{name}' captures str parameter"
                            f" '{cap_name}' which would dangle: a str parameter is"
                            f" a borrowed view of the caller's storage. Use String"
                            f" for an owned capture",
                            node)
                    elif is_own_param and not raw_type.is_value_type():
                        # Owned by the frame, which dies on return: the
                        # local's rule. A @nocopy one read again after the
                        # closure takes the copy too, which C++ refuses
                        # (BUGS.md#escaping-closure-nocopy-capture-no-diagnostic).
                        if self._move_or_copy(node, cap_name,
                                              names_used_after,
                                              copy_reasons, raw_type,
                                              gives=gives):
                            self.ctx.mark_own_param_consumed(cap_name)
                    elif open_type_param(cap_type) is not None:
                        # The parameter form may be a value or a view the
                        # call ends, so the closure holds the storage form:
                        # the hand-written twin's `[x]` at a value type,
                        # its `[&x]` at a reference type.
                        node.storage_captures.add(cap_name)
                        # A last-use capture hands the value on where
                        # `T = Own[X]` (`move_captures`).
                        if (not self._move_or_copy(node, cap_name,
                                                   names_used_after,
                                                   copy_reasons)
                                and self.ctx.slot_step_commits()):
                            # Read again after the closure: at `T = Own[X]`
                            # the closure holds a copy, which the
                            # instantiation reports as the twin warns.
                            t = open_type_param(cap_type)
                            self.ctx.add_own_copy_obligation(
                                own_copy.OwnCopyObligation(
                                    display_type=t, target_type=t,
                                    dest=f"escaping closure '{name}'",
                                    kind=own_copy.KIND_OWN_INSTANTIATION,
                                    hint="use copy() to make this explicit",
                                    diag=Diagnostic(
                                        DiagnosticLevel.WARNING, "",
                                        self.ctx._resolve_loc(node))))
                    elif not is_own_param and (
                            generic_opt_trait_type(cap_type) is not None
                            or cap_type.param_passing()
                            is ParamPassing.POINTER):
                        # The signature passes it by value in a slot the call
                        # ends (a pointer, a pointer variant, the trait's
                        # `std::optional<T>` / `T*`): the closure copies the
                        # slot, which refers to what the argument referred to
                        # -- a temporary included
                        # (BUGS.md#escaping-capture-pointer-slot-temporary).
                        node.slot_captures.add(cap_name)
                    elif not raw_type.is_value_type():
                        # Regular const-ref param: caller's object outlives closure
                        node.ref_captures.add(cap_name)
                else:
                    # Local variable: must copy or move (local dies on return).
                    escaping_locals.add(cap_name)
                    self._move_or_copy(node, cap_name, names_used_after,
                                       copy_reasons, raw_type, gives=gives)
        self._lambda_sibling_reasons(body, def_reasons)
        warn_closure_captures(self.ctx, body, self.deduction.settled_slot,
                              def_reasons)
        func = self.ctx.func.current_function
        if func is not None:
            self._record_escaping_captured_locals(func, body,
                                                  outer_param_names,
                                                  escaping_locals)

    def _nocopy_readonly_capture(self, closure: TpyNestedDef, name: str,
                                 cap_type: TpyType,
                                 kept: 'list[tuple]') -> bool:
        """Refuse escaping `closure`'s capture `name`, which holds readonly
        objects it never gives away (at element paths `kept`), where the
        capture has no copy (`@nocopy`); True when refused."""
        if not self.ctx.is_type_non_copyable(peel_slot(cap_type)):
            return False
        what = ("a readonly @nocopy object" if any(
            self.ctx.is_type_non_copyable(copied_value_type(
                type_component(cap_type, p) or cap_type)) for p in kept)
            else "a readonly object beside a @nocopy one")
        self.ctx.emit_error(
            f"Escaping closure '{closure.func.name}' cannot capture "
            f"'{name}': it holds {what}, which the closure can neither take "
            f"over nor copy", closure)
        return True

    def _record_escaping_captured_locals(
            self, func: TpyFunction, body: list[TpyStmt], params: set[str],
            def_locals: set[str]) -> None:
        """Record the locals of `func` (its `body`, its parameter names
        `params`) a closure that outlives it copies: `def_locals`, the
        locals its escaping nested defs capture, and every by-value
        lambda's captures, at any depth."""
        captured = def_locals | {
            n for lam, _ in value_capture_lambdas(body, nested=True)
            for n in lam.body_captures if n not in params}
        if captured:
            self.function_escaping_captured_locals[func] = frozenset(captured)

    def _move_or_copy(self, closure: TpyNestedDef | TpyLambda, name: str,
                      used_after: set[str] | None,
                      reasons: dict[str, CopyReason],
                      raw_type: TpyType | None = None, *,
                      gives: bool = True) -> bool:
        """THE last-use rule of a capture an escaping closure holds by value
        -- a local, an `Own` parameter, a sibling closure (`raw_type`
        None): moved in when nothing reads it after the closure (True),
        else copied, with the reason its copy warning gives (`used_after`
        None: the closure is not at the top level, so a later read is not
        ruled out). A lambda never moves; only the copy's reason is
        recorded for it. A local that aliases other storage always copies
        (moving would steal it), as does a holder of a readonly object
        (`gives` False, `read_gives`), and a cheap value type copies
        without a warning."""
        if raw_type is not None:
            if not gives:
                # A holder of a readonly object -- a tuple holding one
                # included -- copies it, whatever a move would cost.
                reasons[name] = CopyReason.READONLY
                return False
            if not wants_move(raw_type):
                return False
            if self._capture_aliases_other_storage(name, raw_type):
                reasons[name] = CopyReason.ALIASES
                return False
        if used_after is None:
            reasons[name] = CopyReason.MAY_BE_USED_AFTER
            return False
        if name in used_after:
            reasons[name] = CopyReason.USED_AFTER
            return False
        if isinstance(closure, TpyLambda):
            return False
        closure.move_captures.add(name)
        if (raw_type is not None and not used_after.isdisjoint(
                self.ctx.func.borrow_tracker.borrowers_of(name))):
            reasons[name] = CopyReason.STILL_REACHED
        return True

    def _lambda_sibling_reasons(self, body: list[TpyStmt],
                                def_reasons: IdentityMap) -> None:
        """The reasons a by-value lambda copies the nested defs it captures
        (`_move_or_copy`): whether the body reads them after the lambda's
        top-level statement -- known for a simple statement; one inside a
        compound statement (its header or a block) may be followed by a
        read the top-level rule does not see. Asked only of a lambda that
        captures one."""
        captured_defs = self.ctx.func.closure_captured_defs
        for stmt in body:
            lambdas = [lam for lam, _ in
                       value_capture_lambdas([stmt], nested=True)
                       if captured_defs.get(lam)]
            if not lambdas:
                continue
            used = (None if any(stmt.sub_bodies())
                    else self._names_used_after(body, stmt))
            for lam in lambdas:
                reasons = def_reasons.setdefault(lam, {})
                for name in captured_defs[lam]:
                    self._move_or_copy(lam, name, used, reasons)

    def _escaping_closures(self, body: list[TpyStmt]) -> IdentityMap:
        """The closures of `body` that escape, each mapped to the escaping
        closure that captures it (None for one an escape site hands out
        itself). An escape site hands out a nested def (`nested_def_escapes`)
        or a by-value lambda written anywhere but as a local's value; an
        escaping closure carries the nested defs it captures along, and so
        on to a fixpoint. A lambda bound to a local is taken as called in
        place, even when the local is later handed out through an alias
        (BUGS.md#escaping-lambda-alias-sibling-capture)."""
        fs = self.ctx.func
        local_values: IdentitySet = IdentitySet()

        def on_stmt(s: TpyStmt) -> None:
            if not isinstance(s, TpyVarDecl):
                return
            target, value = s.name, s.init
            if value is not None and target not in fs.global_declarations:
                local_values.add(peel_coerce(value))

        walk_body_stmts(body, lambda e: None, on_stmt)
        reached_via: IdentityMap = IdentityMap()
        work: list[TpyNestedDef | TpyLambda] = []
        for closure in fs.nested_def_escapes:
            reached_via[closure] = None
            work.append(closure)
        for lam, _ in value_capture_lambdas(body):
            if lam not in local_values and lam not in reached_via:
                reached_via[lam] = None
                work.append(lam)
        while work:
            closure = work.pop()
            for node in (fs.closure_captured_defs.get(closure) or {}).values():
                if node not in reached_via:
                    reached_via[node] = closure
                    work.append(node)
        return reached_via

    def _capture_aliases_other_storage(self, name: str,
                                       raw_type: TpyType) -> bool:
        """Whether a captured reference-type local ALIASES another object:
        its single binding is an lvalue (`x = a`, a select with an
        existing-object operand, a borrow-returning call, an element) that
        was not moved through into it. Moving such a local would steal what
        it aliases. A reassigned local is pointer-form, and what its capture
        holds is filed as BUGS.md#escaping-closure-pointer-local-capture;
        other binding kinds keep the owner verdict (BUGS.md entries)."""
        if raw_type.is_value_type():
            return False
        if generic_opt_trait_type(raw_type) is not None:
            # A generic `T | None` local is the twin's value Optional at a
            # value `T` and a pointer at a reference one -- the same copy
            # a captured `T | None` parameter takes, owning nothing.
            return False
        if (name in self.ctx.func.current_reassigned_vars
                or name in self.ctx.func.move_through_vars):
            return False
        decl = self.ctx.func.var_decl_by_name.get(name)
        if decl is None or decl.init is None:
            return False
        return origin_shared(self.ctx, decl.init)

    def _reached_from(self, stmt: TpyStmt, sibling: TpyNestedDef) -> bool:
        """Whether a read of `sibling`'s name at top-level statement `stmt`
        or after it reaches `sibling` (`def_reach.py`): not a def bound in
        a block that has ended by then."""
        func = self.ctx.func.current_function
        if not isinstance(func, TpyFunction):
            return True
        reach = reach_at(self.ctx.def_reach_cache, func, sibling.func.name,
                         stmt)
        return reach.reached is sibling

    def _names_used_after(self, body: list[TpyStmt],
                          nested_node: TpyStmt) -> set[str] | None:
        """Collect names referenced after top-level statement `nested_node`
        of `body` (a nested def, or a statement creating a lambda) -- in
        the statements that follow it, in the lambdas they build, and by
        every sibling `def` those statements can reach. None when it is not
        a top-level statement: what can run after a closure inside a block
        (a loop's next pass, a `try`'s handlers) is not followed here, so
        every capture may be used again
        (BUGS.md#closure-captured-name-moved-at-last-use).

        A sibling def's body is a separate scope, but not for this question:
        it reads the local while the escaping closure is alive, so moving the
        local into that closure would leave the sibling reading a moved-from
        object. Which enclosing locals a sibling reads is not re-derived here
        -- `_analyze_nested_def` decided it, and `TpyNestedDef.captured_names`
        is the authoritative answer (the names it writes through with
        `nonlocal` are already in it). That verdict is read off the node
        itself, never matched by name: two arms of an `if` can hold two
        different defs called the same thing.

        A sibling written after this def can be reached; one written before
        can as soon as a statement after this def names it -- the def such a
        read reaches (`def_reach.py`), never another def of the same name in
        a block that has ended -- or a sibling already reachable captures
        it. The answer is deliberately conservative -- a sibling that is
        named but never called, and a lambda parameter that shadows the
        local, both count -- because the cost of a wrong YES is a copy and
        the cost of a wrong NO is a read of moved-from storage.
        """
        found = False
        after_stmts: list[TpyStmt] = []
        for stmt in body:
            if found:
                after_stmts.append(stmt)
            elif stmt is nested_node:
                found = True
        if not found:
            return None
        names = _collect_body_name_refs(after_stmts, into_lambdas=True)
        siblings: list[TpyNestedDef] = []
        written_after: IdentitySet = IdentitySet()

        def on_stmt(stmt: TpyStmt) -> None:
            if isinstance(stmt, TpyNestedDef) and stmt is not nested_node:
                siblings.append(stmt)

        def on_after_stmt(stmt: TpyStmt) -> None:
            if isinstance(stmt, TpyNestedDef) and stmt is not nested_node:
                written_after.add(stmt)

        walk_body_stmts(body, lambda e: None, on_stmt)
        walk_body_stmts(after_stmts, lambda e: None, on_after_stmt)
        # Fixpoint: a name one sibling captures can be another sibling's.
        merged: IdentitySet = IdentitySet()
        while True:
            newly = [sib for sib in siblings
                     if sib not in merged
                     and (sib in written_after
                          or (sib.func.name in names
                              and self._reached_from(nested_node, sib)))]
            if not newly:
                return names
            for sib in newly:
                merged.add(sib)
                names.update(sib.captured_names)

    def _register_functions_with_overloads(self, functions: list[TpyFunction],
                                           block_defs: frozenset[str]) -> None:
        """Register functions, grouping overload sets: a `typing.overload`
        set is replaced, in `functions`, by its copies (one `@dispatch`
        variant per stub, `TypeRegistrar.copy_overload_sets`), then every
        set registers as one overloaded binding. `block_defs` names the defs
        inside the module's blocks."""
        functions[:] = self.registrar.copy_overload_sets(functions)
        declaration_counts: dict[str, int] = {}
        # A variant's C++ name must not clash with a name the module binds:
        # its defs, the records, protocols, enums and imports already in its
        # attribute table, and its globals (registered later, so read off
        # its statements) -- nor with a def inside a block, which keeps its
        # C++ name in the namespace an unqualified call resolves in.
        function_names = (frozenset(f.name for f in functions)
                          | frozenset(self.ctx.module_attributes or ())
                          | self.ctx.module_bound_names | block_defs)
        for func in functions:
            declaration_counts[func.name] = declaration_counts.get(func.name, 0) + 1

        # `copy_overload_sets` checked the sets; each is now `@dispatch`.
        dispatch_sets: dict[str, list[TpyFunction]] = {}
        for func in functions:
            if func.is_overload_stub:
                dispatch_sets.setdefault(func.name, []).append(func)
                continue
            if func.builtin_decorator_key:
                # Register minimal FunctionInfo so the key flows through exports.
                # return_type comes from func (already VOID-substituted by
                # parse.resolve_refs); this FunctionInfo is used for
                # decorator-key lookup, not call resolution.
                marker = FunctionInfo(
                    name=func.name, params=[], return_type=func.return_type,
                    builtin_decorator_key=func.builtin_decorator_key,
                )
                self.ctx.registry.register_function(marker)
                # Refresh the attribute-table binding to point at the
                # registry's list -- pre-pop installed a placeholder
                # FunctionInfo without builtin_decorator_key, which
                # exports.functions does NOT use here (the registry's
                # special one wins).
                install_binding(
                    self.ctx.module_attributes, func.name,
                    SymbolKind.FUNCTION,
                    self.ctx.registry.get_function(func.name),
                )
                continue
            self.registrar.register_function(func, unique_declaration=declaration_counts[func.name] == 1)

        for name, stubs in dispatch_sets.items():
            self.registrar.register_overload_group(stubs, function_names)

    def _validate_recursive_union_paths(self, module: TpyModule) -> None:
        """For every alias tagged as recursive in `resolve_refs`, verify that
        every self-reference goes through an indirecting container. Runs
        post-registration so the field walk in `validate_recursive_union_paths`
        can see same-module RecordInfo / TypeDef entries.
        """
        if not module.recursive_union_names:
            return
        from ..cycle_detection import validate_recursive_union_paths
        for alias_name in module.recursive_union_names:
            entry = module.type_aliases.get(alias_name)
            if entry is None:
                continue
            alias_type, alias_loc = entry[0], entry[1]
            if not isinstance(alias_type, UnionType):
                continue
            err = validate_recursive_union_paths(
                alias_name, alias_type.members, type_params=entry[2])
            if err is not None:
                raise SemanticError(err, loc=alias_loc)

    def _detect_recursive_unions(self, module: TpyModule) -> None:
        """Detect type cycles and tag union aliases as recursive.

        Runs after all records are registered but before type alias registration.
        Tags aliases in module.recursive_union_names (codegen emits wrapper structs).
        """
        # Build inputs: record fields and non-recursive union aliases
        record_fields: dict[str, list[tuple[str, TpyType]]] = {}
        for record in module.all_records():
            record_fields[record.name] = [(f.name, f.type) for f in record.fields]

        union_aliases: dict[str, tuple[TpyType, ...]] = {}
        alias_locs: dict[str, object] = {}
        for name, entry in module.type_aliases.items():
            typ, loc = entry[0], entry[1]
            if isinstance(typ, UnionType) and name not in module.recursive_union_names:
                union_aliases[name] = typ.members
                alias_locs[name] = loc

        if not union_aliases:
            return

        cycles = detect_type_cycles(record_fields, union_aliases)

        for cycle in cycles:
            # Validate indirection: cycle must have at least one indirected edge
            if cycle.is_fully_unindirected():
                edge = cycle.first_unindirected_edge()
                assert edge is not None
                if edge.field_name:
                    msg = (
                        f"Types form an infinite-size cycle: "
                        f"field '{edge.field_name}' in '{edge.source}' references "
                        f"'{edge.target}' without indirection -- "
                        f"use Box[{edge.target}] or another indirecting container"
                    )
                else:
                    msg = (
                        f"Types form an infinite-size cycle through "
                        f"'{edge.source}' and '{edge.target}' -- "
                        f"use Box or another indirecting container to break the cycle"
                    )
                # At least one node must be an alias (cycles are reachable
                # from alias nodes only), so loc should never be None here.
                loc = alias_locs.get(edge.source) or alias_locs.get(edge.target)
                raise SemanticError(msg, loc)

            # Tag union aliases in this cycle as recursive. A *generic* alias
            # reaching this point is recursive transitively (through a record
            # or another alias) rather than via a direct self-ref -- direct
            # generic self-refs are tagged at parse-resolution and excluded
            # from the cycle graph above. v1 supports only direct identity
            # recursion, so reject the transitive case with a clear diagnostic.
            for alias_name in cycle.alias_names:
                entry = module.type_aliases.get(alias_name)
                if entry is not None and entry[2]:
                    others = [n for n in cycle.path if n != alias_name]
                    through = f" (through {', '.join(others)})" if others else ""
                    raise SemanticError(
                        f"alias '{alias_name}' participates in a type "
                        f"cycle{through}; mutual recursion across generic "
                        f"aliases is not supported",
                        alias_locs.get(alias_name),
                    )
                module.recursive_union_names.add(alias_name)

    def _register_union_wrappers(self, module: TpyModule) -> None:
        """Register this module's recursive union aliases in the compiler-wide
        `union_wrapper_index`. The index is keyed by the canonical member tuple
        (and, when None is a direct member, also by the non-None subset) so a
        narrowed-by-None type still resolves to the same wrapper.

        Sema is the authoritative source: each module's pass writes its own
        entries with `setdefault` (idempotent), accumulating across the
        compilation. Downstream lookups go through `UnionType.wrapper_info()`
        / `UnionType.needs_wrapper()`.
        """
        if not module.recursive_union_names:
            return
        compiler = get_current_compiler()
        if compiler is None:
            return
        index = compiler.union_wrapper_index
        # Use the codegen-flavor (file-derived) name -- the entry point's
        # ctx.module_name is "__main__" for runtime semantics, but
        # codegen filters `info.origin == self.module_name` against the
        # file name. They must agree.
        module_name = self.ctx.cpp_module_name
        for alias_name in module.recursive_union_names:
            entry = module.type_aliases.get(alias_name)
            if entry is None:
                continue
            typ = entry[0]
            if not isinstance(typ, UnionType):
                continue
            # Generic recursive aliases are keyed by their on-type alias_info
            # (RecursiveAliasInstanceType), not the member-tuple index -- their
            # members carry unbound TypeParamRefs that must not leak into the
            # concrete-union index.
            if entry[2]:
                continue
            info = RecursiveUnionInfo(
                name=alias_name, full_members=typ.members, origin=module_name,
            )
            index.setdefault(typ.members, info)
            non_none = tuple(m for m in typ.members if not is_void_like_type(m))
            if len(non_none) < len(typ.members):
                index.setdefault(non_none, info)

    def _validate_record_method_linkage(self, module: TpyModule) -> None:
        """Check per-record linkage rules against each method:
        @native classes require stub bodies; regular classes disallow
        stub bodies (except @overload stubs) and @native("...") decorators.

        Runs after `parse.resolve_refs` so base-resolution
        errors fire first (previously these checks ran at parse time
        and could mask those errors).
        """
        for record in module.all_records():
            for method in record.methods:
                if record.linkage != RecordLinkage.DEFAULT:
                    if not method.is_stub:
                        raise SemanticError(
                            "Methods on @native classes must have '...' "
                            "body (stub declaration)",
                            loc=record.loc,
                        )
                else:
                    check_regular_class_method(record, method)

    def _fix_recursive_optional_annotations(self, module: TpyModule) -> None:
        """Fix annotations where a recursive union alias + None was flattened.

        The parser eagerly expands same-module aliases, so `Expr | None`
        (where `Expr = Lit | BinOp`) becomes UnionType(NoneType, Lit, BinOp).
        This pass converts that back to OptionalType(AliasRef("Expr")) by
        matching the non-None members against the alias definitions.

        When the alias's own definition already includes None (e.g.
        `JsonValue = None | bool | ... | list[JsonValue]`), a bare reference
        expands the same way -- but the input is the alias itself, not
        `Alias | None`. The type stays as the full UnionType so downstream
        passes (is-None narrowing, match dispatch with `case None:`) keep
        the NoneType member visible.

        Only covers module-level declarations (function signatures, record
        fields, top-level vars); local annotations are resolved during body
        analysis.
        """
        # Build reverse map: frozenset(alias non-None members) -> (alias name, alias_has_none)
        alias_by_members: dict[frozenset, tuple[str, bool]] = {}
        for name in sorted(module.recursive_union_names):
            entry = module.type_aliases.get(name)
            if entry is not None:
                # Generic recursive aliases have parameterized use sites
                # (RecursiveAliasInstanceType), never a bare expanded union, so
                # the member-set reverse map does not apply -- and their members
                # carry TypeParamRefs that would mis-key it.
                if entry[2]:
                    continue
                typ = entry[0]  # entry[0] is the body type
                if isinstance(typ, UnionType):
                    alias_has_none = any(
                        is_void_like_type(m) for m in typ.members
                    )
                    non_none = frozenset(
                        m for m in typ.members
                        if not is_void_like_type(m)
                    )
                    alias_by_members.setdefault(non_none, (name, alias_has_none))

        if not alias_by_members:
            return
        compiler = get_current_compiler()

        def _fix(typ: TpyType) -> TpyType:
            if not isinstance(typ, UnionType):
                return typ.map_inner_types(lambda t: _fix(t))
            non_none = [m for m in typ.members if not is_void_like_type(m)]
            if len(non_none) == len(typ.members):
                return typ.map_inner_types(lambda t: _fix(t))
            # A keyed wrapper body holding None is its alias itself; the
            # member-set view could name another alias with equal members.
            if typ.wrapper_key is not None:
                return typ
            entry = alias_by_members.get(frozenset(non_none))
            own = typ.none_of
            if (own is not None and compiler is not None
                    and own[1] in module.recursive_union_names):
                d = compiler.own_alias_decl(*own)
                if d is not None and d.decl_module == self.ctx.module_name:
                    return OptionalType(AliasRef(d.decl_name, module=d.decl_module, decl=d))
            if entry is None:
                return typ.map_inner_types(lambda t: _fix(t))
            alias_name, alias_has_none = entry
            if alias_has_none:
                return typ
            own_decl = (compiler.own_alias_decl(self.ctx.module_name, alias_name)
                        if compiler is not None else None)
            return OptionalType(AliasRef(alias_name, module=self.ctx.module_name,
                                         decl=own_decl))

        def _fix_func(func: TpyFunction) -> None:
            for i, (pname, typ) in enumerate(func.params):
                fixed = _fix(typ)
                if fixed is not typ:
                    func.params[i] = (pname, fixed)
            if func.return_type is not None:
                fixed = _fix(func.return_type)
                if fixed is not func.return_type:
                    func.return_type = fixed

        for func in module.functions:
            _fix_func(func)
        for record in module.all_records():
            for f in record.fields:
                fixed = _fix(f.type)
                if fixed is not f.type:
                    f.type = fixed
            for method in record.methods:
                _fix_func(method)
        if module.top_level_stmts:
            for stmt in module.top_level_stmts:
                if isinstance(stmt, TpyVarDecl) and stmt.type is not None:
                    fixed = _fix(stmt.type)
                    if fixed is not stmt.type:
                        stmt.type = fixed

    def _validate_type_alias_members(
        self, alias_name: str, typ: TpyType, loc: 'SourceLocation | None'
    ) -> None:
        """Validate that all NominalType members in a type alias are registered."""
        self.type_ops.check_spelled_type(typ, loc)
        # Recursive union aliases have self-referencing NominalType placeholders
        # inside their members -- safety was already validated.
        if alias_name in self.ctx.recursive_union_names:
            return
        members: list[TpyType] = []
        if isinstance(typ, UnionType):
            members = list(typ.members)
        elif isinstance(typ, NominalType):
            members = [typ]
        for m in members:
            # Bare NominalType reference in an alias body -- the registry
            # lookup is the actual check. Exclude resolved types (which have
            # a _module_qname) and protocols.
            if (isinstance(m, NominalType) and not m.is_protocol
                    and not m._module_qname):
                if self.ctx.registry.get_record(m.name) is None:
                    raise SemanticError(
                        f"Type alias '{alias_name}' references unknown type '{m.name}'",
                        loc,
                    )

    def _finalize_written_type(self, typ: TpyType) -> TpyType:
        """`typ`, resolved from a written annotation after the module's
        annotations were finalized, finalized as they were: a generic
        recursive alias minted (`_finalize_alias_refs`)."""
        return self._finalize_alias_refs(typ)

    def _alias_lookup_for_finalize(
        self, name: str, defining_module: 'str | None' = None,
    ) -> 'tuple[TypeAliasInfo, str, str] | None':
        """Resolve a referenced alias name to (info, qname, short_name),
        covering both local and imported aliases, or None if not an alias.

        The qname is the defining module + the alias's original name --
        collision-proof across modules that define same-short-named aliases,
        and consistent whether the alias is referenced from its own module or
        an importer (both resolve to the defining module's name).

        A qualified reference (`treelib.Tree[int]`) carries the defining module
        on the AliasRef; that resolves against the defining module's table
        *first*, so it never mis-resolves to a same-short-named local/imported
        alias (`import other; other.Tree` while a local `Tree` exists). Bare
        references pass `defining_module=current`, which falls through to the
        imported-first / local path below.

        Imported aliases are checked next: `from m import Tree` also registers
        a local entry, so a local-first lookup would mis-stamp the importer's
        module name onto the qname (diverging from the defining module's body,
        which the importer inherits via the shared alias_info)."""
        decl = None
        if defining_module is not None and defining_module != self.ctx.module_name:
            compiler = get_current_compiler()
            decl = compiler.own_alias_decl(defining_module, name) if compiler is not None else None
        if decl is None:
            decl = self.ctx.bound_alias(name)
        if decl is None:
            return None
        if is_published(decl, TypeAliasInfo.decl_module):
            return decl, f"{decl.decl_module}.{decl.decl_name}", decl.decl_name
        return decl, f"{self.ctx.module_name}.{name}", name

    def _finalize_alias_refs(self, typ: TpyType,
                             loc: 'SourceLocation | None' = None) -> TpyType:
        """Rewrite a generic-recursive `AliasRef` placeholder into the
        semantic `RecursiveAliasInstanceType`, recursing through inner types.
        An instance minted in a type written at `loc` forms the classes it
        names there, which the check of the written type could not see.

        Non-generic recursive aliases keep their bare `AliasRef` self-ref
        (their use sites stay UnionType + union_wrapper_index)."""
        if isinstance(typ, AliasRef):
            looked = (
                (typ.decl, f"{typ.decl.decl_module}.{typ.decl.decl_name}", typ.decl.decl_name)
                if typ.decl is not None and is_published(typ.decl, TypeAliasInfo.decl_module)
                else self._alias_lookup_for_finalize(typ.name, typ.module))
            if (looked is not None and looked[0].type_params
                    and looked[0].is_recursive):
                info, qname, _short = looked
                new_args = tuple(
                    self._finalize_alias_refs(a) if isinstance(a, TpyType) else a
                    for a in typ.args
                )
                # Identity AND the C++ render key are the qname: codegen
                # qualifies another module's alias from it, so a same-module alias
                # and an imported same-short-named one never collide on
                # rendering. `typ.name` is carried only as the local display
                # short (`_short()` / `__str__` / same-module bare fallback).
                minted = RecursiveAliasInstanceType(qname, new_args,
                                                    typ.spelled or typ.name, info)
                if loc is not None:
                    # Forming a class answers its copy obligations, which
                    # read record traits: after the `types` seal.
                    self.ctx.after_types(
                        lambda: self.type_ops.note_class_formations(minted, loc))
                return minted
        return keep_anchor(typ, typ.map_inner_types(
            lambda t: self._finalize_alias_refs(t, loc)))

    def _reachable_alias_decls(self, module: TpyModule, compiler: Any
                               ) -> 'Iterator[TypeAliasInfo]':
        """The alias declarations a use site in `module` can name: those
        its own cells bind and those the modules it imports declare
        (`m.Tree`)."""
        for cell in (self.ctx.module_attributes or {}).values():
            if (decl := cell_alias_decl(cell)) is not None:
                yield decl
        for m in module.user_module_imports:
            if (c := compiler.modules.get(m)) is not None:
                yield from c.exports.type_aliases.values()

    def _reaches_generic_recursive_alias(self, module: TpyModule) -> bool:
        """Whether a use site in `module` can name a generic recursive alias
        this module or a module it imports declares or binds (a re-export
        reaches past the modules it imports). Decided once per module:
        every constant's walk, the bodies' and the use-site finalization
        ask it."""
        if self._alias_reach is None or self._alias_reach[0] is not module:
            compiler = get_current_compiler()
            self._alias_reach = (module, compiler is not None and any(
                d.is_recursive and d.type_params
                for d in self._reachable_alias_decls(module, compiler)))
        return self._alias_reach[1]

    def _body_ref_finalizer(self, module: TpyModule
                            ) -> 'Callable[[TpyType], TpyType] | None':
        """What the strict body-ref walk applies to each annotation it
        meets: alias finalization, where an alias needs it."""
        return (self._finalize_alias_refs
                if self._reaches_generic_recursive_alias(module) else None)

    def _finalize_generic_recursive_aliases(self, module: TpyModule) -> None:
        """Convert the parser's generic-recursive `AliasRef` placeholders into
        `RecursiveAliasInstanceType` across alias bodies and all annotation
        slots, using the sema-registry alias_info (parse-resolve runs against
        a separate registry and cannot mint the semantic type).

        Single conversion point so use-site instances and recursive children
        share one alias_info source. Runs both for locally-defined generic
        recursive aliases (whose bodies get finalized) and for modules that
        merely *use* an imported one (use sites still need conversion). See
        docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md."""
        compiler = get_current_compiler()
        own = {n: d for n in module.type_aliases
               if compiler is not None
               and (d := compiler.own_alias_decl(self.ctx.module_name, n)) is not None}
        generic_rec = {n for n in module.recursive_union_names
                       if (d := own.get(n)) is not None and d.type_params}
        if not self._reaches_generic_recursive_alias(module):
            return
        # Alias bodies: the registered TypeAliasInfo (read by alternatives
        # expansion) and the cross-phase tuple (read by codegen + export).
        for n in generic_rec:
            info = own[n]
            info.body = self._finalize_alias_refs(info.body)
            entry = module.type_aliases.get(n)
            if entry is not None:
                module.type_aliases[n] = (
                    (self._finalize_alias_refs(entry[0], entry[1]),)
                    + tuple(entry[1:])
                )
        # Any other alias body naming one is a written type: it forms what
        # the instance names (its uses are expanded where they are written).
        for n, entry in module.type_aliases.items():
            if n not in generic_rec:
                self._finalize_alias_refs(entry[0], entry[1])
        # Use sites in annotations.
        for func in module.functions:
            self._finalize_func_aliases(func)
        for record in module.all_records():
            for f in record.fields:
                f.type = self._finalize_alias_refs(f.type, f.loc or record.loc)
            for method in record.methods:
                self._finalize_func_aliases(method)
            # RecordInfo carries registration-time snapshots of the ctor and
            # method signatures, built before this pass, so their alias
            # placeholders are stale and must be finalized here too. (Free
            # functions register after this pass, so their FunctionInfo is
            # already finalized; protocol signatures are finalized below.)
            info = self.ctx.registry.get_record(record.name)
            if info is not None:
                # The classified bases are inputs of the record traits and
                # of the MRO, both computed after this pass.
                info.parents = [self._finalize_alias_refs(p, record.loc)
                                for p in info.parents]
                info.implemented_protocols = [
                    self._finalize_alias_refs(p, record.loc)
                    for p in info.implemented_protocols]
                if info.init_params:
                    info.init_params = [
                        (n, self._finalize_alias_refs(t), d)
                        for (n, t, d) in info.init_params
                    ]
                if info.field_ctor is not None:
                    for pi in info.field_ctor.params:
                        pi.type = self._finalize_alias_refs(pi.type)
                for overloads in info.methods.values():
                    for fi in overloads:
                        if fi.return_type is not None:
                            fi.return_type = self._finalize_alias_refs(fi.return_type)
                        for pi in fi.params:
                            pi.type = self._finalize_alias_refs(pi.type)
        # Protocol method signatures are another registration-time snapshot:
        # the registry ProtocolInfo (shared with the TypeDef payload) is read
        # by conformance + protocol-call dispatch; the AST copy is separate.
        for protocol in module.protocols:
            self._finalize_method_signatures(protocol.methods)
            pinfo = self.ctx.registry.scan_by_short_name(protocol.name)
            if pinfo is not None:
                self._finalize_method_signatures(pinfo.methods)
        if module.top_level_stmts:
            self._finalize_stmts_aliases(module.top_level_stmts)

    def _finalize_method_signatures(self, methods: list[MethodSignature]) -> None:
        for msig in methods:
            for i, (name, typ) in enumerate(msig.params):
                new = self._finalize_alias_refs(typ)
                if new is not typ:
                    msig.params[i] = (name, new)
            if msig.return_type is not None:
                msig.return_type = self._finalize_alias_refs(msig.return_type)

    def _finalize_func_aliases(self, func: TpyFunction) -> None:
        # A nested def's slot still unresolved is finalized where the strict
        # walk at close resolves it (`resolve_body_refs`).
        def fin(t: Any, loc: 'SourceLocation | None' = None) -> Any:
            return self._finalize_alias_refs(t, loc) if isinstance(t, TpyType) else t

        if func.return_type is not None:
            func.return_type = fin(func.return_type, func.loc)
        for i, (name, typ) in enumerate(func.params):
            new = fin(typ, func.loc)
            if new is not typ:
                func.params[i] = (name, new)
        if func.vararg_type is not None:
            func.vararg_type = fin(func.vararg_type)
        if func.kwarg_type is not None:
            func.kwarg_type = fin(func.kwarg_type)
        if func.body:
            self._finalize_stmts_aliases(func.body)

    def _finalize_stmts_aliases(self, stmts: 'list') -> None:
        """Convert generic-recursive AliasRef placeholders in local variable
        annotations. Local annotations that resolve at parse-resolution (via
        resolve_refs `_walk_body`) carry the same placeholders as signatures
        and must be finalized too; the rest are finalized by the strict walk
        at close that resolves them (`resolve_body_refs`)."""
        for stmt in stmts:
            if isinstance(stmt, TpyVarDecl) and isinstance(stmt.type, TpyType):
                stmt.type = self._finalize_alias_refs(stmt.type)
            if isinstance(stmt, TpyNestedDef):
                self._finalize_func_aliases(stmt.func)
                continue
            for body in stmt.sub_bodies():
                self._finalize_stmts_aliases(body)

    def _analyze_constants(self, module: TpyModule) -> None:
        """Type every constant of the module from its declaration, before
        parameter defaults, the module's statements and the bodies read
        them: the module's `Final` globals in source order, then each
        class's constants, a base's before its subclasses'. A constant's
        initializer reads only literals and earlier constants, so its type
        depends on declarations alone; one whose annotation leaves the type
        to the value (`Final`, `Final[_]`, `ClassVar`) is deduced here."""
        stmts = module.top_level_stmts or []
        finals = [s for s in stmts
                  if isinstance(s, TpyVarDecl) and isinstance(s.type, FinalType)]
        if finals:
            self._enter_constant_context()
            try:
                for stmt in finals:
                    # Analyzed before the component closes: its type
                    # references are decided now (no macro edits it later).
                    if self.ctx.parser_resolver is not None:
                        resolve_body_refs(module, self.ctx.parser_resolver,
                                          finalize=self._body_ref_finalizer(module),
                                          stmts=[stmt])
                    self.stmts.analyze_module_constant(stmt)
                    record_reads(self.ctx, stmt, self.deduction.settled_slot)
                # No body settles a constant's initializer, and it reads
                # nothing a settle would decide.
                self.ctx.write_operation_records()
            finally:
                self._exit_constant_context()
        records = module.all_records()
        for record in records:
            self._analyze_class_constants(record)
        # A base may be declared after a class deriving from it, so a
        # shadow is checked once every class is registered and typed.
        for record in records:
            info = self.ctx.registry.get_record(record.name)
            if info is not None and info.class_constants:
                self.registrar.check_class_constant_shadows(info)

    def _enter_constant_context(self, *, class_body: bool = False) -> None:
        """Analyze constant initializers in a scope of their own under the
        module's (a class body's, when `class_body`), so name resolution
        reads module-level bindings."""
        self.ctx.reset_function_tracking()
        self.ctx.func.current_function = CLASS_CONSTANT_CONTEXT
        self.ctx.func.current_scope = Scope(parent=self.ctx.global_scope)
        self.ctx.func.current_ns = Namespace(parent=self.ctx.global_ns,
                                             class_body=class_body)

    def _exit_constant_context(self) -> None:
        drop_stranded(self.ctx)
        self.ctx.func.current_function = None
        self.ctx.func.current_scope = None
        self.ctx.func.current_ns = None

    def _analyze_class_constants(self, record: TpyRecord) -> None:
        """Type each class constant and validate its initializer is a
        compile-time constant. The initializers are analyzed in the class
        body's namespace, which binds in source order each name the body
        gives a value before them -- classified as a default's names are
        (`body_binding`): an earlier constant with its declaration, so a
        later one may read it as its kind allows
        (`SemanticContext.constant_reads`); a nested class as that class;
        a field, a method or a native constant as a body binding no
        initializer reads. An annotation-only field binds nothing, as in
        CPython.
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None or not record_info.class_constants:
            return
        bindings = sorted(
            [*record_info.body_locs.items(),
             *((name, cc.loc) for name, cc in record_info.class_constants.items()
               if cc.default_expr is None and name not in record_info.body_locs)],
            key=lambda b: (b[1].line, b[1].column) if b[1] is not None else (0, 0))

        self._enter_constant_context(class_body=True)
        body_ns = self.ctx.func.current_ns
        try:
            for name, _loc in bindings:
                head = body_binding(self.ctx, record_info, name)
                cc_fld = record_info.class_constants.get(name)
                if cc_fld is None or cc_fld.default_expr is None:
                    # @native extern binding: no initializer to analyze, its
                    # spelled type settled at registration.
                    body_ns.bind(_body_name_binding(name, head))
                    continue
                is_final = record_info.is_final_class_constant(name)
                holed = contains_hole(cc_fld.type)
                typed = self.stmts.type_constant(
                    cc_fld.default_expr,
                    FinalType(cc_fld.type) if is_final
                    else ClassVarType(cc_fld.type),
                    label=f"class constant '{record.name}.{name}'",
                    at=cc_fld.loc,
                    coerce_label=f"class constant '{record.name}.{name}'",
                    boundary=boundary_of(cc_fld, "default"),
                    scope_record=record.name,
                    written=record.written_annotations.get(name))
                cc_fld.type = typed.declared
                if holed:
                    # A spelled type's written form was published where the
                    # registration settled its storage.
                    publish_written_type(self.ctx, cc_fld, typed.written)
                cc_fld.default_expr = typed.init
                record_reads(self.ctx, typed.init, self.deduction.settled_slot)
                if typed.runtime:
                    record_info.runtime_class_constants.add(name)
                decl = ConstantDecl(
                    ConstantKind.FINAL if is_final else ConstantKind.CLASS_VAR,
                    cc_fld.loc, typed.runtime)
                if is_final:
                    publish_constant_value(self.ctx, decl, typed.init,
                                           typed.declared, cc_fld)
                body_ns.bind(NameBinding(
                    kind=BindingKind.VARIABLE, name=name, type=cc_fld.type,
                    constant=decl, class_body=head.body))
            self.ctx.write_operation_records()
        finally:
            self._exit_constant_context()

    def _analyze_record_methods(self, record: TpyRecord) -> None:
        """Analyze all methods of a record."""
        with self.ctx.record_scope(record):
            try:
                self._analyze_record_methods_in_scope(record)
            except SemanticError as e:
                # Under the record, which names the copy's signature.
                self._note_overload_copy(e)
                raise

    def _analyze_record_methods_in_scope(self, record: TpyRecord) -> None:
        for method in record.methods:
            # A bodyless set member has no body; a bodied @dispatch variant
            # (a `typing.overload` copy among them) is analyzed as any method.
            if method.is_overload_stub and method.is_stub:
                continue

            self.ctx.reset_function_tracking()
            own_copy_mark = self.ctx.own_copy_mark()
            self.ctx.func.current_function = method
            self.ctx.func.body_root = method
            # Resolve return type (sets is_protocol for cross-module imports)
            method.return_type = make_ref(self.type_ops.resolve_type(method.return_type))
            scope = Scope(parent=self.ctx.global_scope)
            self.ctx.func.current_scope = scope

            local_ns = Namespace(parent=self.ctx.type_param_levels(
                self.ctx.global_ns, record, method))
            self.ctx.func.current_ns = local_ns
            self.bind_receiver(method, record, scope, local_ns)

            resolved_params = self._resolve_body_params(method)

            # __next__ must have an explicit non-void return type annotation
            if method.name == "__next__" and isinstance(method.return_type, VoidType):
                raise self._error(
                    "__next__ method must have a return type annotation",
                    method
                )

            # Track consuming method for ownership propagation through fields
            prev_consuming = self.ctx.in_consuming_method
            self.ctx.in_consuming_method = method.is_consuming

            self._note_signature_formations(method, resolved_params)

            # Shared core: bind params, prescan, analyze body
            scan = self.stmts._prescan_and_analyze_body(method, resolved_params, scope, local_ns)

            # Finalize nested def escape analysis (same as _analyze_function)
            self._finalize_nested_def_escapes()

            # Warn if __next__ has no raise StopIteration (likely infinite loop);
            # a binding's C++ handles StopIteration.
            if (method.name == "__next__" and not is_binding(method)
                    and not _body_has_raise(method.body, qnames.STOP_ITERATION)):
                self.ctx.warning(
                    "__next__() has no 'raise StopIteration' -- "
                    "iterator will loop forever if caller exhausts it",
                    method
                )

            if method.name == "__init__":
                self._require_leading_base_init_calls(method, record)
                self._check_init_field_assignments(method, record)
                self._require_parent_init_call(method, record)

            # Validate __del__ methods
            if method.name == "__del__":
                record_info = self.ctx.registry.get_record(record.name)
                if self.ctx.func.super_del_call is not None:
                    # super().__del__() must be the last non-docstring statement
                    last_real_stmt = MethodAnalyzer.find_last_non_docstring_stmt(method.body)
                    if last_real_stmt is not None and not is_super_del_call(last_real_stmt):
                        raise self._error(
                            "super().__del__() must be the last statement in __del__",
                            self.ctx.func.super_del_call
                        )
                elif record_info and record_info.parents:
                    # No super().__del__() but parent(s) may have __del__. Any parent
                    # with __del__ runs automatically after this destructor.
                    parent_has_del = False
                    for p in record_info.parents:
                        if not hasattr(p, 'name'):
                            continue
                        parent_info = self.ctx.registry.get_record_for_type(p)
                        if parent_info and parent_info.get_method("__del__") is not None:
                            parent_has_del = True
                            break
                    if parent_has_del:
                        self.ctx.warning(
                            "Parent class has __del__() which will be called automatically by C++ "
                            "after this destructor runs. Unlike Python, you do not need "
                            "super().__del__() -- but it also means the parent destructor "
                            "always runs even without an explicit call.",
                            method
                        )

            self.deduction.resolve_all()
            self.ctx.note_opt_trait_slots(method)

            if method.is_generator or method.is_async:
                self._collect_generator_locals(method, local_ns, exclude_self=True)
            self.compat.drain_deferred_escape_checks()
            self._park_yield_root_checks()
            # After the deduction, as a function body's: its declared-slot
            # checks read the settled types.
            finalize_pointer_tuples(self.ctx, method, nested=False,
                                    compat=self.compat)
            self.ctx.in_consuming_method = prev_consuming

            # Store Phase 1 local mutation facts on the method body's own
            # FunctionInfo. A @overload implementation has none (callers
            # resolve against its stubs), so its facts land on the first stub's
            # and Phase 2 / the receiver write fact work through that one.
            record_info = self.ctx.registry.get_record(record.name)
            if record_info is not None and analyzes_body(method):
                method_fi = body_method_info(record_info, method)
                if (method_fi is not None
                        and method_fi.direct_mutated_params is None
                        and method_fi.originating_module == self.ctx.module_name):
                    self._stamp_frame_materials(
                        method, method_fi,
                        receiver_self_type(record, self.ctx.registry)
                        if method.is_consuming else None)
                    stamp_may_interrupt(self.ctx, method, method_fi)
                    param_list = [pname for pname, _ in method.params]
                    slot_written = method_fi.root.slot_written_params
                    direct = slot_written | frozenset(
                        i for i, pname in enumerate(param_list)
                        if pname in self.ctx.func.current_mutated_param_names
                    )
                    method_fi.direct_mutated_params = direct
                    method_fi.direct_protocol_only_mutated_params = (
                        self._protocol_only_params(param_list))
                    method_fi.direct_self_mutated = self.ctx.func.current_self_mutated
                    method_fi.call_edges = list(self.ctx.func.current_call_edges)
                    method_fi.mutated_params = direct | self._receiver_deferred_params(param_list)
                    method_fi.representational_type_params = frozenset(self.ctx.func.current_representational_params)
                    (method_fi.own_copy_obligations,
                     method_fi.own_copy_forwards) = self.ctx.own_copy_drain(own_copy_mark)
                    method_fi.opt_trait_slots = own_copy.opt_trait_slots(
                        method_fi.own_copy_obligations)
                    # Structural mutation facts (append/insert/clear/del/etc.)
                    direct_struct = slot_written | frozenset(
                        i for i, pname in enumerate(param_list)
                        if pname in self.ctx.func.current_struct_mutated_param_names
                    )
                    if self.ctx.func.current_self_struct_mutated:
                        direct_struct = direct_struct | frozenset({-1})
                    method_fi.direct_structural_mutated_params = direct_struct
                    method_fi.structural_mutated_params = direct_struct
                    direct_elem = slot_written | frozenset(
                        i for i, pname in enumerate(param_list)
                        if pname in self.ctx.func.current_elem_mutated_param_names
                    )
                    if "self" in self.ctx.func.current_elem_mutated_param_names:
                        direct_elem = direct_elem | frozenset({-1})
                    method_fi.direct_elem_mutated_params = direct_elem
                    method_fi.elem_mutated_params = direct_elem
                    # 8b: Return borrow facts
                    returned = frozenset(
                        i for i, pname in enumerate(param_list)
                        if pname in self.ctx.func.current_returned_param_names
                    )
                    if "self" in self.ctx.func.current_returned_param_names:
                        returned = returned | frozenset([-1])
                    # Generator and async methods: union the frame's param
                    # captures, mirroring the free-function finalize. The
                    # frame's self reference is not represented as -1 yet, a
                    # lifetime gap only; see BUGS.md.
                    if method.is_generator or method.is_async:
                        returned = returned | TypeRegistrar.generator_borrow_param_indices(
                            [p.type for p in method_fi.params])
                    method_fi.return_borrows_from = returned
                    method_fi.return_lends_self_storage = (
                        "self" in self.ctx.func.current_storage_returned_param_names)
                    self._publish_addr_escapes(method_fi, param_list)

            self._warn_unconsumed_own_params(method)
            self._store_analysis_results(method, scan)

            self.ctx.func.current_scope = None
            self.ctx.func.current_function = None
            self.ctx.func.current_ns = None

        # Multi-base init-call coverage check. Runs after all method bodies
        # are analyzed so expr.unbound_self_parent_type is set on any
        # BaseN.__init__(self, ...) calls in the child __init__.
        record_info_for_init = self.ctx.registry.get_record(record.name)
        if record_info_for_init is not None:
            self.registrar.validate_multi_base_init_calls(record, record_info_for_init)

    def bind_receiver(self, method: TpyFunction, record: TpyRecord,
                      scope: Scope, ns: Namespace) -> None:
        """Bind the receiver method `method` of `record` takes on entry, in
        its body's `scope` and `ns`: `self` the class's instance (readonly
        in a readonly method), `cls` the class itself."""
        receiver = method.receiver_name
        if receiver == "self":
            self_named = receiver_self_type(record, self.ctx.registry)
            self_type = param_as_declared(self_named, method.declared_readonly)
            scope.define("self", self_type)
            self.ctx.declare_local("self", scope.depth, block_depth=0)
            self.ctx.func.definitely_assigned.add("self")
            ns.bind_variable("self", self_type)
        elif receiver == "cls":
            # `cls` is a second name for the defining record, not a value:
            # a RECORD binding, so every consumer that already handles a
            # bare class name (constructor calls, class constants,
            # ClassVar writes, static dispatch) resolves it unchanged.
            # On an enum's companion it names the ENUM the same way
            # (`cls.Red`, `cls(1)`, `cls[s]`, `cls.other()`).
            if record.enum_companion_of is not None:
                ns.bind(NameBinding(
                    kind=BindingKind.ENUM, name="cls",
                    enum_type=receiver_self_type(record, self.ctx.registry),
                    is_sema_alias=True))
            elif (cls_info := self.ctx.registry.get_record(record.name)) is not None:
                ns.bind(NameBinding(
                    kind=BindingKind.RECORD, name="cls", record_info=cls_info,
                    is_sema_alias=True))

    def _check_init_field_assignments(self, method: TpyFunction, record: TpyRecord) -> None:
        """Enforce the two-section __init__ model.

        The init section is the leading prefix of super().__init__() +
        self.field = expr (own fields only, each at most once). Everything
        after the first statement that breaks this pattern is the body section.

        At the split point:
        - Own fields not initialized + no default ctor -> error.
        - Own fields not initialized + has default ctor -> warning (CPython gap).
        - self.method() call with uninitialized fields in RHS -> warning.

        In the body section (depth > 0 branches):
        - @nocopy field assigned -> error (copy assignment deleted).
        - __del__ field assigned -> error (destructor on default-constructed value).
        - Other fields: silently allowed (e.g. accumulation in a loop body).
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return
        # Native types manage their own construction in C++
        if record_info.is_native:
            return
        # Own fields for split-point and missing-field checks
        own_fields: dict[str, FieldInfo] = {f.name: f for f in record_info.fields}
        # All fields (incl. inherited) for branch-body safety checks
        all_fields = self._collect_all_fields(record_info)
        if not own_fields and not all_fields:
            return

        # --- Find split point ---
        # Parent-initializer calls all sit in the leading run (already
        # enforced), so the field inits start where that run ends.
        init_section_fields: set[str] = set()
        split_idx = len(method.body)
        leading_end = init_leading_run_end(method.body)
        if any(self._base_init_sets_message(record_info, stmt)
               for stmt in method.body[:leading_end]):
            init_section_fields.add(qnames.EXCEPTION_MESSAGE_FIELD)

        for i in range(leading_end, len(method.body)):
            stmt = method.body[i]
            if is_init_trivia(stmt):
                continue
            if (isinstance(stmt, TpyAssign)
                    and isinstance(stmt.target, TpyFieldAccess)
                    and isinstance(stmt.target.obj, TpyName)
                    and stmt.target.obj.name == "self"
                    and stmt.target.field in all_fields
                    and stmt.target.field not in init_section_fields):
                field_name = stmt.target.field
                # Warn if RHS calls self.method() while fields are still uninitialized
                uninit = set(own_fields.keys()) - init_section_fields
                if uninit and expr_contains_self_method_call(stmt.value):
                    self._warning(
                        f"instance method called in __init__ before all fields are initialized; "
                        f"the method may access uninitialized fields",
                        stmt
                    )
                init_section_fields.add(field_name)
                continue
            # Not a valid init-section statement: this is the split point
            split_idx = i
            break

        # Collect all fields assigned unconditionally (depth 0) in the full body.
        # Fields in this set are OK even if not in init section: they will be
        # assigned in the constructor body before any branch or method call uses them.
        depth0_assigned: set[str] = {
            stmt.target.field
            for stmt in method.body
            if (isinstance(stmt, TpyAssign)
                and isinstance(stmt.target, TpyFieldAccess)
                and isinstance(stmt.target.obj, TpyName)
                and stmt.target.obj.name == "self")
        }

        # --- Check fields at split point ---
        first_error: SemanticError | None = None

        if own_fields:
            split_node = method.body[split_idx] if split_idx < len(method.body) else None
            for field_name, field_info in own_fields.items():
                if field_name in init_section_fields:
                    continue
                if field_name in depth0_assigned:
                    # Field is assigned unconditionally in the body (just not in the
                    # init section), so it will be initialized before first use.
                    continue
                if field_info.default_value is not None or field_info.default_expr is not None:
                    continue
                field_type = field_info.type
                # A field naming a TYPE parameter is decided per instantiation; an
                # open extent alone holds its element, so the element is checked.
                if record.type_params and contains_type_kind_param(field_type):
                    continue
                if self.protocols._is_default_constructible(field_type):
                    self._warning(
                        f"field '{field_name}' is not initialized before the constructor body; "
                        f"it will be default-constructed in C++ "
                        f"(in CPython, the attribute would not exist)",
                        split_node
                    )
                else:
                    err = self._error(
                        f"field '{field_name}' of type '{str(field_type)}' has no default "
                        f"constructor and is not initialized before the constructor body",
                        split_node
                    )
                    if first_error is None:
                        first_error = err

        # --- Check branch assignments in body (all fields incl. inherited) ---
        def walk_body(stmts: list[TpyStmt], depth: int) -> None:
            nonlocal first_error
            for stmt in stmts:
                if isinstance(stmt, TpyAssign):
                    target = stmt.target
                    if (depth > 0
                            and isinstance(target, TpyFieldAccess)
                            and isinstance(target.obj, TpyName)
                            and target.obj.name == "self"
                            and target.field in all_fields):
                        field_name = target.field
                        field_type = all_fields[field_name].type
                        if self._type_has_del_or_nocopy(field_type):
                            type_name = str(field_type)
                            err = self._error(
                                f"field '{field_name}' of type '{type_name}' assigned inside "
                                f"control flow in __init__; '{type_name}' is move-only or has "
                                f"'__del__', so it must be initialized unconditionally before "
                                f"any branch",
                                stmt
                            )
                            if first_error is None:
                                first_error = err
                elif isinstance(stmt, TpyIf):
                    walk_body(stmt.then_body, depth + 1)
                    walk_body(stmt.else_body, depth + 1)
                elif isinstance(stmt, (TpyWhile, TpyForEach)):
                    walk_body(stmt.body, depth + 1)
                    walk_body(stmt.orelse, depth + 1)

        walk_body(method.body, 0)

        if first_error is not None:
            raise first_error

    def _base_init_sets_message(self, record_info: RecordInfo,
                                stmt: TpyStmt) -> bool:
        """A leading parent-initializer call that initializes the class's own
        `message` field (`TypeRegistry.base_init_message_arg`)."""
        if not is_base_init_call(stmt):
            return False
        assert isinstance(stmt, TpyExprStmt)
        call = stmt.expr
        assert isinstance(call, TpyMethodCall)
        return self.ctx.registry.base_init_message_arg(record_info, call) is not None

    def _collect_all_fields(self, record_info: RecordInfo) -> dict[str, FieldInfo]:
        """Collect all fields from a record and its ancestors, walking MRO base-first.

        Child fields override ancestor fields with the same name (last-write-wins
        in dict semantics, consistent with Python attribute shadowing).
        """
        result: dict[str, FieldInfo] = {}
        for anc_rec in self.ctx.registry.iter_field_ancestors(record_info, reverse=True):
            for f in anc_rec.fields:
                result[f.name] = f
        for f in record_info.fields:
            result[f.name] = f
        return result

    def _require_leading_base_init_calls(
        self, method: TpyFunction, record: TpyRecord,
    ) -> None:
        """Reject a parent-initializer call (`super().__init__(...)` or
        `Base.__init__(self, ...)`) that the C++ member initializer list
        cannot run with its CPython meaning: one outside the leading run of
        `__init__`, one whose initializer no direct base runs, and a second
        call initializing the same direct base (`base_init_direct_base`, the
        base each call constructs).

        C++ runs base constructors from the member initializer list, ahead of
        every body statement, once per direct base, while CPython runs each
        call in place -- so only a call nothing observable precedes keeps its
        meaning (a docstring or `pass` precedes nothing observable; a
        multi-base `__init__` calls one base after another).
        """
        end = init_leading_run_end(method.body)
        leading: IdentitySet[TpyExpr] = IdentitySet(
            stmt.expr for stmt in method.body[:end]
            if isinstance(stmt, TpyExprStmt) and is_base_init_call(stmt))
        registry = self.ctx.registry
        record_info = registry.get_record(record.name)
        initialized: IdentityMap[RecordInfo, str] = IdentityMap()
        for call, spelling in self.ctx.func.base_init_calls:
            if call not in leading:
                raise self._error(
                    f"{spelling} must be the first statement in __init__", call)
            parent_type = call.super_parent_type or call.unbound_self_parent_type
            target = (registry.get_record_for_type(parent_type)
                      if parent_type is not None else None)
            if target is None or record_info is None:
                continue
            base_type = call.base_init_direct_base
            base = (registry.get_record_for_type(base_type)
                    if base_type is not None else None)
            if base is None:
                raise self._error(
                    self._not_direct_base_message(record_info, target), call)
            first = initialized.get(base)
            if first is not None:
                raise self._error(
                    f"'{base.display_name}' is initialized twice in "
                    f"'{record_info.display_name}.__init__' ('{first}' "
                    f"already initializes it); a base is constructed "
                    f"exactly once", call)
            initialized[base] = spelling

    def _not_direct_base_message(self, record_info: RecordInfo,
                                 target: RecordInfo) -> str:
        """The diagnostic for a parent-initializer call naming `target`, an
        ancestor no direct base of `record_info` constructs with `target`'s
        `__init__`. The hint names the direct base that leads to `target`,
        and `super().__init__(...)` only when it initializes that same base."""
        registry = self.ctx.registry
        via = next((rec for rec in (registry.get_record_for_type(p)
                                    for p in record_info.parents
                                    if isinstance(p, NominalType))
                    if rec is not None
                    and registry.is_subclass_of_record(rec, target)), None)
        head = (f"'{target.display_name}' is not a direct base of "
                f"'{record_info.display_name}'")
        if via is None:
            return head
        via_call = f"'{via.display_name}.__init__(self, ...)'"
        super_base = registry.super_init_direct_base(record_info)
        if (super_base is not None
                and registry.get_record_for_type(super_base) is via):
            return f"{head}; call 'super().__init__(...)' or {via_call}"
        return f"{head}; call {via_call}"

    def _require_parent_init_call(
        self, method: TpyFunction, record: TpyRecord,
    ) -> None:
        """Check a single-base child `__init__` that skips its parent's
        initializer (`super().__init__(...)` / `Base.__init__(self, ...)`,
        mirroring `is_base_init_call`) against what it owes the parent
        (`TypeRegistry.base_init_duty`, the rule
        `validate_multi_base_init_calls` applies per base of a multi-base
        class): skipping a CALL base is a warning, and any skipped base needs
        a C++ default constructor, or the child's constructor could not be
        built.
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None or record_info.is_native:
            return
        if len(record_info.parents) != 1:
            return
        skipped = skipped_base_inits(self.ctx.registry, record_info, method)
        if not skipped:
            return
        [(parent, duty)] = skipped
        if duty is BaseInitDuty.CALL:
            warn = skipped_base_init_warning(
                self.ctx.registry, record_info, parent, method, single_base=True)
            if warn is not None:
                self.ctx.warning(warn, method)
                return
        msg = skipped_base_ctor_error(
            self.ctx.registry, record.name, parent, method, single_base=True)
        if msg is not None:
            raise self._error(msg, method)

    def _type_has_del_or_nocopy(self, field_type: TpyType) -> bool:
        """Check if a type (or any ancestor in its MRO) has __del__ or is @nocopy."""
        inner = field_type
        if isinstance(inner, OwnType):
            inner = inner.wrapped
        inner = unwrap_readonly(inner)
        rec = self.ctx.registry.get_record_for_type(inner)
        if rec is None:
            return False
        return (self.ctx.registry.has_finalizer(rec) or rec.is_nocopy
                or any(anc.is_nocopy for anc in
                       self.ctx.registry.iter_ancestor_records(rec)))

    def _analyze_top_level(self, carrier: TpyFunction,
                           function_globals: set[str], *,
                           declaration_only: bool = False,
                           synthetic: TpyStmt | None = None) -> None:
        """Analyze the module's statements as the body of its `__tpy_init`
        carrier, on the function-body path.

        A `declaration_only` (native) module generates no code, so any
        statement there but an import, a bare declaration, a `native_global`
        binding or an inert docstring / `pass` is rejected; `synthetic` is
        the compiler-injected `__name__` declaration.
        """
        stmts = carrier.body
        self.ctx.reset_function_tracking()
        self.ctx.func.current_function = carrier
        scope = Scope(parent=self.ctx.global_scope)
        self.ctx.func.current_scope = scope
        # Module names live in the global namespace: what the statements
        # bind there is what every other body reads.
        self.ctx.func.current_ns = self.ctx.global_ns

        # A global some function rebinds through `global` can change between
        # two module-level statements: foreign storage for the replay.
        scan = self.stmts._prescan_and_analyze_body(
            carrier, [], scope, self.ctx.global_ns,
            foreign_globals=function_globals)
        if declaration_only:
            # A `native_global` binding's linkage is decided by analyzing it.
            for stmt in stmts:
                if stmt is not synthetic and not _declares_only(stmt):
                    raise self.ctx.error(
                        f"module-level statement not allowed in "
                        f"{NATIVE_MODULE}: '{self.ctx.module_name}' is "
                        f"declaration-only", stmt)
        self.deduction.resolve_all()
        self.compat.drain_deferred_escape_checks()
        warn_closure_captures(self.ctx, stmts, self.deduction.settled_slot)
        # The top level settles as every body does.
        self.compat.settle_owning_reads(stmts)
        self._store_analysis_results(carrier, scan)

        self.ctx.func.current_function = None
        self.ctx.func.current_scope = None
        self.ctx.func.current_ns = None

    def get_expr_type(self, expr: TpyExpr) -> Optional[TpyType]:
        """Get the cached type of an expression."""
        return self.ctx.get_expr_type(expr)

    @property
    def head_kept_args(self) -> 'IdentitySet':
        """The fresh arguments compound heads keep (`SemanticContext`)."""
        return self.ctx.head_kept_args

    @property
    def call_arg_writes(self) -> 'IdentityMap':
        """Each committed call's write record (`SemanticContext`)."""
        return self.ctx.call_arg_writes

    @property
    def head_kept_borrows(self) -> 'IdentitySet':
        """The borrows out of kept arguments heads make (`SemanticContext`)."""
        return self.ctx.head_kept_borrows

    @property
    def head_enclosed_roots(self) -> 'IdentitySet':
        """The head objects a later-read binding borrows (`SemanticContext`)."""
        return self.ctx.head_enclosed_roots

    def is_last_use(self, expr: 'TpyExpr | None') -> bool:
        """Sema's last-use verdict for one name read (`SemanticContext.is_last_use`)."""
        return self.ctx.is_last_use(expr)

    def read_owns_storage(self, read: TpyName) -> bool:
        """Whether name read `read`'s binding owns its storage
        (`TypeCompatibility.read_owns_storage`)."""
        return self.compat.read_owns_storage(read)

    def recorded_handover(self, arg: TpyExpr) -> 'OwningArg | None':
        """`SemanticContext.recorded_handover`."""
        return self.ctx.recorded_handover(arg)

    def read_gives(self, read: TpyExpr) -> bool:
        """Whether read `read` may hand its object on as far as its access
        goes (`TypeCompatibility.read_gives`)."""
        if isinstance(read, TpyName):
            # A name read's verdict is the one recorded at the read.
            return not self.ctx.keeps(read)
        return self.compat.read_gives(read)

    def _register_implicit_module_variable(self, module_name: str,
                                            original_name: str,
                                            local_name: str) -> bool:
        """Promote an IMPORTED_NAME to VARIABLE when the implicit module
        re-exports a module-level constant.

        The parser's special handling for ``tpy`` / ``typing`` / ``builtins``
        skips ``user_module_imports``, so the regular
        ``_register_user_module_import`` path doesn't run on imports from these
        modules. Records / functions / type aliases already have dedicated
        resolution paths in the implicit-module branch; module-level variables
        do not. This helper covers the variable-only case so re-exported
        constants (e.g. ``__version__`` from a native module
        ``tpy/__init__.py``) become first-class VARIABLE bindings instead of
        being rejected at use site as "not a variable".
        """
        module_info = self.ctx.registry.get_module(module_name)
        if module_info is None or module_info.is_builtin:
            return False
        if not module_info.variables or original_name not in module_info.variables:
            return False
        var_info = module_info.variables[original_name]
        self.ctx.global_scope.define(local_name, var_info.type)
        self.ctx.global_ns.bind_variable(
            local_name, var_info.type,
            import_source=(module_name, original_name))
        # Install into the attribute table so use-site checks that read
        # `module_attributes` (e.g. the imported-global seeding of THIR's
        # global scope, `pointer_globals`) find non-value imports and emit the right deref / pointer
        # qualification. Without this, a non-value-typed implicit-stdlib
        # variable would lose its `(*x)` indirection at use sites.
        install_binding(
            self.ctx.module_attributes, local_name,
            SymbolKind.VARIABLE, var_info.type,
            defining_module=module_name, canonical_name=original_name,
        )
        return True

    def _source_cell(self, module: str, name: str) -> 'Any':
        """`module`'s attribute cell for `name`, or None."""
        compiler = get_current_compiler()
        source = compiler.compiled_module(module) if compiler is not None else None
        return source.module_attributes.get(name) if source is not None else None

    def _bind_imported_alias(self, module: str, original_name: str,
                             local_name: str, *, through_star: bool = False,
                             relay_ok: bool = False) -> bool:
        """Bind `local_name` to the alias `module`'s cell `original_name`
        records: the declaration it names, with the declarer it records.
        A named import takes only an alias `module` declares; a star import
        also one `module` imported, except a generic recursive alias, whose
        uses the resolver refuses (BUGS.md#alias-reexport-not-found)."""
        cell = self._source_cell(module, original_name)
        decl = cell_alias_decl(cell)
        if decl is None:
            return False
        relayed = reexported_alias(cell.binding) is not None
        if relayed and not relay_ok:
            return False
        definer = cell.binding.defining_module or _alias_definer(decl, module)
        canonical = cell.binding.canonical_name or original_name
        if relayed and decl.is_recursive and decl.type_params:
            # Kept bound through the relay: the resolver refuses each use
            # (`Compiler.star_refused_alias`).
            definer, canonical = module, original_name
        if through_star:
            if get_current_compiler().bind_star_alias(
                    self.ctx.module_attributes, local_name, decl, definer, canonical):
                self.ctx.imported_names[local_name] = (definer, canonical)
                self.ctx.global_ns.bind_imported_name(local_name, definer, canonical)
            else:
                # The binding the module keeps: the star's import record
                # must not name the relay for it.
                held = self.ctx.module_attributes[local_name].binding
                if held.defining_module is not None:
                    kept = (held.defining_module, held.canonical_name or local_name)
                    self.ctx.imported_names[local_name] = kept
                    self.ctx.global_ns.bind_imported_name(local_name, *kept)
                else:
                    self.ctx.imported_names.pop(local_name, None)
            return True
        install_binding(
            self.ctx.module_attributes, local_name, SymbolKind.TYPE_ALIAS, decl,
            defining_module=definer, canonical_name=canonical)
        return True

    def _register_all_tpy_type_aliases(self) -> None:
        """Bind every alias `tpy` declares (`from tpy import *`)."""
        compiler = get_current_compiler()
        tpy = compiler.compiled_module("tpy") if compiler is not None else None
        for name in (tpy.exports.type_aliases if tpy is not None else ()):
            self._bind_imported_alias("tpy", name, name, through_star=True)

    def _source_alias_body(self, module: str, name: str) -> 'TpyType':
        """The body of the alias `module`'s cell `name` records."""
        return cell_alias_decl(self._source_cell(module, name)).body

    def _bind_star_reexport(self, module: str, original_name: str, local_name: str) -> None:
        """Bind a star-imported name `module` only re-exports to what
        `module`'s cell records: the declaration of an alias, or the
        definer's export of anything else (`from utils import *` where
        utils re-imports it)."""
        if self._bind_imported_alias(module, original_name, local_name,
                                     through_star=True, relay_ok=True):
            return
        cell = self._source_cell(module, original_name)
        definer = cell.binding.defining_module if cell is not None else None
        if definer is None or self.ctx.registry.modules.get(definer) is None:
            return
        canonical = cell.binding.canonical_name or original_name
        self.ctx.imported_names[local_name] = (definer, canonical)
        self.ctx.global_ns.bind_imported_name(local_name, definer, canonical)
        self._register_user_module_import(definer, canonical, local_name)

    def _register_nested_with_alias(self, items, register_fn,
                                    original_name: str, local_name: str) -> None:
        """Register nested children of `original_name` from `items` (a name -> info
        dict) under both the canonical key (`Outer.Inner`) and -- when the import
        is aliased -- the alias-prefixed key (`L.Inner`). Mirrors the pre-register
        pattern used for the flat record above.
        """
        if not items:
            return
        prefix = original_name + "."
        aliased = local_name != original_name
        for canonical, info in items.items():
            if not canonical.startswith(prefix):
                continue
            register_fn(info, canonical)
            if aliased:
                register_fn(info, local_name + canonical[len(original_name):])

    def _register_from_attribute_binding(
        self, src_binding, local_name: str, module_name: str,
        original_name: str,
    ) -> bool:
        """Register an imported name when the source's per-kind dicts
        haven't materialized yet but its attribute-table binding has
        (cycle re-export). Dispatches on `src_binding.kind` to install
        the same registry/global_ns/attribute-table state the per-kind
        branches in `_register_user_module_import` would, so downstream
        consumers see the import. Returns True on success.
        """
        ult_mod = src_binding.defining_module or module_name
        ult_name = src_binding.canonical_name
        kind = src_binding.kind
        info = src_binding.info
        if kind == SymbolKind.FUNCTION:
            func_infos = info if isinstance(info, list) else [info]
            self.ctx.registry.register_function_group(local_name, func_infos)
            if len(func_infos) > 1:
                self.ctx.global_ns.bind(NameBinding(
                    kind=BindingKind.FUNCTION,
                    name=local_name,
                    func_infos=func_infos,
                ))
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.FUNCTION, func_infos,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True
        if kind == SymbolKind.RECORD:
            self.ctx.registry.register_record(info, local_name)
            if local_name != original_name:
                self.ctx.registry.register_record(info, original_name)
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.RECORD, info,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True
        if kind in (SymbolKind.PROTOCOL_STATIC, SymbolKind.PROTOCOL_DYNAMIC):
            self.ctx.registry.register_protocol(info, local_name)
            self.ctx.global_ns.bind_imported_name(local_name, module_name, original_name)
            install_binding(
                self.ctx.module_attributes, local_name,
                kind, info,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True
        if kind == SymbolKind.ENUM:
            self.ctx.registry.register_enum(info, local_name)
            if local_name != original_name:
                self.ctx.registry.register_enum(info, original_name)
            self.ctx.global_ns.bind_enum(info, name=local_name)
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.ENUM, info,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True
        if kind in (SymbolKind.OPAQUE, SymbolKind.PARSER_KEYWORD):
            # Parser keywords / builtin types have no analyzer registry
            # registration (the parser resolves them via TypeDef /
            # decorator schemas) and no `global_ns` counterpart (use
            # sites for these names go through the parser's
            # `_name_index` route, not the namespace lookup). We only
            # propagate the per-module attribute binding so consumers'
            # `from M import X` (explicit or star) and the cycle
            # re-export pre-pop both find the chain entry. The lack of
            # a `global_ns.bind_imported_name` here is intentional --
            # adding it would shadow the parser-keyword fallback path
            # in `_analyze_name` and break the bootstrap that lets
            # `@builtin_decorator` resolve before sema runs.
            install_binding(
                self.ctx.module_attributes, local_name,
                kind, info,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True
        return False

    def _register_user_module_import(self, module_name: str, original_name: str, local_name: str,
                                     from_star_import: bool = False) -> bool:
        """Register an imported item from a user module.

        Looks up the item in the unified registry (user modules are registered
        as ModuleInfo before analysis) and registers it in the appropriate
        namespace (function, record, or protocol).

        Returns True if the name was found and registered, False if not found
        (only possible when from_star_import is True).

        When from_star_import is True, names not found in the module's exports
        are silently skipped (they may be re-imported names visible in the
        source but not in the compiled module's ModuleInfo).
        """
        module_info = self.ctx.registry.get_module(module_name)
        if module_info is None:
            # Module not in registry - may be a macro module (loaded
            # via macro_registry but never registered as a compiled
            # module). Install a macro binding when applicable so
            # downstream re-export chases find the macro.
            macro_chain = self._resolve_macro_chain(module_name, original_name)
            if macro_chain is not None:
                ult_mod, ult_name, kind = macro_chain
                install_binding(
                    self.ctx.module_attributes, local_name,
                    kind, None,
                    defining_module=ult_mod, canonical_name=ult_name,
                )
            return True
        if module_info.is_builtin:
            # Builtin module (no user file shadowing it), skip to let builtin handling work
            return True

        # Check for function (list of overloads in ModuleInfo)
        if module_info.functions and original_name in module_info.functions:
            func_infos = module_info.functions[original_name]
            # Skip callable registration for special_handling builtins
            # (e.g. native_global in tpy.extern). Statement interception in
            # statements.py looks up the IMPORTED_NAME binding's import_source;
            # registering a function group here would clobber that binding.
            # Still record the import so re-export works.
            if func_infos and func_infos[0].special_handling:
                install_binding(
                    self.ctx.module_attributes, local_name,
                    SymbolKind.FUNCTION, func_infos,
                    defining_module=module_name, canonical_name=original_name,
                )
                return True
            self.ctx.registry.register_function_group(local_name, func_infos)
            if len(func_infos) > 1:
                self.ctx.global_ns.bind(NameBinding(
                    kind=BindingKind.FUNCTION,
                    name=local_name,
                    func_infos=func_infos,
                ))
            # Attribution matches `_extract_declaration_exports`'s
            # function re-export logic: defining_module is the ultimate
            # definer (originating_module); canonical_name is the
            # function's name in that module.
            ult_mod = func_infos[0].originating_module if func_infos else None
            ult_name = func_infos[0].name if func_infos else original_name
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.FUNCTION, func_infos,
                defining_module=ult_mod or module_name,
                canonical_name=ult_name,
            )
            return True

        # Check for record
        if module_info.records and original_name in module_info.records:
            record_info = module_info.records[original_name]
            # Register with local name for lookup (and original name for type resolution)
            self.ctx.registry.register_record(record_info, local_name)
            if local_name != original_name:
                self.ctx.registry.register_record(record_info, original_name)
            # Also register nested types so Outer.Inner resolves in the importing module.
            self._register_nested_with_alias(
                module_info.records, self.ctx.registry.register_record,
                original_name, local_name)
            self._register_nested_with_alias(
                module_info.enums, self.ctx.registry.register_enum,
                original_name, local_name)
            # Install with the chain-flattened attribution: defining_module
            # is the *ultimate* definer (record_info.defining_module),
            # canonical_name is the record's name in that module.
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.RECORD, record_info,
                defining_module=record_info.defining_module,
                canonical_name=record_info.name,
            )
            return True

        # Check for protocol
        if module_info.protocols and original_name in module_info.protocols:
            protocol_info = module_info.protocols[original_name]
            # Register with local name for lookup (supports aliases)
            self.ctx.registry.register_protocol(protocol_info, local_name)
            # Also bind in namespace so it can be resolved as a type
            self.ctx.global_ns.bind_imported_name(local_name, module_name, original_name)
            # Install with chain-flattened attribution: defining_module
            # is the *ultimate* definer (protocol_info.module), canonical
            # name is the protocol's name in that module. Mirrors the
            # records / enums / functions paths above; the prior
            # `defining_module=module_name` (immediate import source)
            # caused chain re-exports through `pkg/__init__.py` to
            # qualify protocols via the intermediate package, which
            # broke `RefAdapter` instantiation when the package's own
            # `using` was suppressed for sibling-cycle reasons.
            ult_mod = protocol_info.module if protocol_info.module else module_name
            install_binding(
                self.ctx.module_attributes, local_name,
                protocol_kind_for(protocol_info.is_dynamic), protocol_info,
                defining_module=ult_mod, canonical_name=protocol_info.name,
            )
            return True

        # Check for type alias
        if self._bind_imported_alias(module_name, original_name, local_name,
                                     through_star=from_star_import):
            typ = self._source_alias_body(module_name, original_name)
            # Implicitly import member record types so codegen can qualify them
            if isinstance(typ, UnionType) and module_info.records:
                for member in typ.members:
                    if isinstance(member, NominalType) and member.name in module_info.records:
                        if self.ctx.registry.get_record(member.name) is None:
                            rec = module_info.records[member.name]
                            self.ctx.registry.register_record(rec, member.name)
            return True

        # Check for enum
        if module_info.enums and original_name in module_info.enums:
            enum_type = module_info.enums[original_name]
            self.ctx.registry.register_enum(enum_type, local_name)
            # Also register under original name: the parser resolves aliases
            # back to original names for type annotations (NominalType("Color")
            # even when the alias is "C")
            if local_name != original_name:
                self.ctx.registry.register_enum(enum_type, original_name)
            self.ctx.global_ns.bind_enum(enum_type, name=local_name)
            # Install with chain-flattened attribution: defining_module
            # is the ultimate declaring module (EnumInfo.module_name),
            # canonical_name is the enum's name in that module.
            einfo = enum_info_of(enum_type)
            ult_mod = einfo.module_name if (einfo and einfo.module_name) else module_name
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.ENUM, enum_type,
                defining_module=ult_mod, canonical_name=enum_type.name,
            )
            return True

        # Check for variable
        if module_info.variables and original_name in module_info.variables:
            var_info = module_info.variables[original_name]
            self.ctx.global_scope.define(local_name, var_info.type)
            self.ctx.global_ns.bind_variable(
                local_name, var_info.type,
                import_source=(module_name, original_name))
            # Install with the chain-flattened ultimate defining module
            # so the consumer's `.hpp` renders the definer's qname
            # directly (matters when the immediate source is a
            # native_module facade with no .hpp).
            ult_mod, ult_name = resolve_definer(
                self.ctx.registry, module_name, original_name,
                SymbolKind.VARIABLE)
            install_binding(
                self.ctx.module_attributes, local_name,
                SymbolKind.VARIABLE, var_info.type,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True

        # @builtin_type/@builtin_decorator stubs and parser keywords are handled
        # at parse time, not exported by .py files -- silently skip them here.
        if is_parser_keyword(module_name, original_name):
            return True
        if (self.ctx.registry.get_builtin_type_key(original_name) or
                self.ctx.registry.get_builtin_decorator_key(original_name)):
            return True

        # `from pkg import submod` where submod is itself a registered user
        # module: bind it as a MODULE so consumer code can do
        # `submod.X(...)` / `submod.Type` qualified access (mirrors CPython
        # which treats the imported name as the submodule namespace object).
        submodule_qname = f"{module_name}.{original_name}"
        if self.ctx.registry.get_module(submodule_qname) is not None:
            self.ctx.global_ns.bind_module(submodule_qname, alias=local_name)
            return True

        # Macro re-export (Phase 6): the source module may itself be a
        # macro module that registers `original_name`, or it may be a
        # plain module that re-exports a macro. Walk the chain to find
        # the ultimate macro source and install a binding so consumer
        # sites pick up the macro under the right registry key.
        macro_chain = self._resolve_macro_chain(module_name, original_name)
        if macro_chain is not None:
            ult_mod, ult_name, kind = macro_chain
            install_binding(
                self.ctx.module_attributes, local_name,
                kind, None,
                defining_module=ult_mod, canonical_name=ult_name,
            )
            return True

        # Cycle re-export fallback: the per-kind dicts on the source
        # ModuleInfo may not yet hold `original_name` because the source
        # is a cycle peer whose bind_imports hasn't run. Consult the
        # source's pre-populated attribute table, and if it has a
        # re-export binding, dispatch on kind to register the imported
        # name in the analyzer's registry just as the per-kind branches
        # above would.
        if module_info is not None and module_info.module_attributes is not None:
            src_cell = module_info.module_attributes.get(original_name)
            if src_cell is not None:
                if self._register_from_attribute_binding(
                        src_cell.binding, local_name, module_name, original_name):
                    return True

        # Star imports include all public names from the source (matching
        # CPython), but not all of them have entries in ModuleInfo (e.g.
        # re-imported names like int32 from tpy). Skip those so the caller
        # doesn't bind them as coming from this module.
        if from_star_import:
            return False

        line = self.ctx.user_module_import_lines.get(module_name)
        raise self.ctx.error_from_loc(
            f"'{original_name}' not found in module '{module_name}'",
            SourceLocation(line=line) if line else None)

    def _resolve_macro_chain(
        self, module_name: str, name: str,
    ) -> 'tuple[str, str, SymbolKind] | None':
        """Find the ultimate macro source for `(module_name, name)` by
        first probing the macro registry directly (handles macro
        modules that aren't registered as compiled modules) then
        walking the binding chain.

        Returns (defining_module, canonical_name, SymbolKind), or None
        if no chain reaches a macro. Used by `_register_user_module_import`
        when the per-kind dict branches miss -- macros aren't tracked
        in the per-kind dicts on `ModuleInfo`.
        """
        registry = self.ctx.macro_registry
        if registry is None:
            return None
        for kind, getter in (
            (SymbolKind.CLASS_MACRO, registry.get_macro),
            (SymbolKind.CALL_MACRO, registry.get_call_macro),
            (SymbolKind.RESOLVER_MACRO, registry.get_resolver_macro),
            (SymbolKind.BUILDER_MACRO, registry.get_builder_macro),
        ):
            if getter(module_name, name) is not None:
                return (module_name, name, kind)
        result = walk_attribute_chain(
            self.ctx.registry, module_name, name, is_macro_kind)
        if result is None:
            return None
        ult_mod, ult_name, bd = result
        return (ult_mod, ult_name, bd.kind)

    def _note_overload_copy(self, error: SemanticError) -> None:
        """An error in a `typing.overload` implementation's body, met in
        the copy one stub declares, names that stub: the body is checked
        once per stub, at each stub's types."""
        func = self.ctx.func.current_function
        record = self.ctx.record_ctx.record
        stub = func.overload_stub if func is not None else None
        if stub is None:
            return
        fi = (body_method_info(self.ctx.registry.get_record(record.name), func)
              if func.is_method and record is not None
              else body_function_info(self.ctx.registry, func))
        shown = (self.compat.variant_text(func.name, fi) if fi is not None
                 else func.name)
        error.message += f"\nnote: checked at the @overload signature '{shown}'"

    def _expand_function_macros_in(
        self, defs: Sequence[tuple[TpyRecord | None, TpyFunction]],
        module: TpyModule,
    ) -> None:
        """Run the @function_macro decorators of each of `defs`. Every def
        is visited (one with no pending macros is a cheap no-op) so an
        unresolved macro decorator errors rather than being dropped."""
        for record, func in defs:
            run_function_macros(func, self.ctx, self.ctx.module_name,
                                module_data=module.macro_data,
                                record=record)

    def _skip_body_analysis(self, func: TpyFunction) -> bool:
        """Functions Pass 7 does not analyze, so their expr_types stay empty:
        bodyless stubs and generator expressions (analyzed where
        written)."""
        return not analyzes_body(func)

    def _expand_builder_traces(
        self, defs: Sequence[tuple[TpyRecord | None, TpyFunction]],
    ) -> None:
        """Run the builder-trace expander on each of `defs` (a snapshot:
        the records / functions it splices into the module are the next
        round of `expand_bodies`).

        No-op when no @builder_macro classes are registered.
        """
        if (self.ctx.macro_registry is None
                or not self.ctx.macro_registry.has_builder_macros()):
            return
        for record, func in defs:
            self._expand_builder_trace_body(
                func, f"{record.name}.{func.name}" if record else func.name)

    def _expand_builder_trace_body(self, func: TpyFunction, function_qname: str) -> None:
        """Run BuilderTraceExpander on a function/method body in place.

        No-op when the macro registry has no @builder_macro classes or
        the body is empty.
        """
        if not func.body:
            return
        if (self.ctx.macro_registry is None
                or not self.ctx.macro_registry.has_builder_macros()):
            return
        expander = BuilderTraceExpander(
            ctx=self.ctx, registrar=self.registrar,
            module=self._module, function_being_traced=function_qname,
        )
        new_body = expander.expand(func.body)
        if new_body is not None:
            # A summary of the replaced list would go stale.
            assert func.body not in self.ctx.write_summaries
            func.body = new_body

    def _expand_builder_trace_top_level(self, stmts: list[TpyStmt]) -> None:
        """Run BuilderTraceExpander on module top-level statements in place.

        Mutates ``stmts`` directly (the caller passed in module.top_level_stmts).
        """
        if not stmts:
            return
        if (self.ctx.macro_registry is None
                or not self.ctx.macro_registry.has_builder_macros()):
            return
        expander = BuilderTraceExpander(
            ctx=self.ctx, registrar=self.registrar,
            module=self._module, function_being_traced="<module>",
        )
        new_stmts = expander.expand(stmts)
        if new_stmts is not None:
            # A summary of the rewritten list would go stale.
            assert stmts not in self.ctx.write_summaries
            stmts[:] = new_stmts

    def _resolve_builder_macro_chain(
        self, module_name: str, name: str,
    ) -> str | None:
        """Return the defining module of the builder macro reachable via
        the binding chain from `(module_name, name)`, or None if the
        chain doesn't end at a BUILDER_MACRO binding. Used by
        `_populate_macro_deps` to fold a re-exported builder macro's
        MACRO_DEPS into the consumer's macro_ns.
        """
        result = walk_attribute_chain(
            self.ctx.registry, module_name, name,
            is_kind(SymbolKind.BUILDER_MACRO))
        return result[0] if result is not None else None

    def _populate_macro_deps(self, module: TpyModule) -> None:
        """Populate macro_ns with exports from MACRO_DEPS of used macro modules.

        Collects dependency modules from all macro modules referenced by records
        in this module, then binds their public exports (records, functions,
        enums) into macro_ns -- a shadow namespace below global_ns so user
        bindings always take priority.
        """
        macro_reg = self.ctx.macro_registry
        if macro_reg is None:
            return

        # Collect all macro dep modules from records that have macros.
        # Maps dep_module -> name_filter (None = all exports, list = specific names).
        dep_modules: dict[str, list[str] | None] = {}

        def _merge(mod_name: str) -> None:
            for dep, names in macro_reg.get_deps(mod_name).items():
                if dep not in dep_modules:
                    dep_modules[dep] = names
                elif dep_modules[dep] is None or names is None:
                    dep_modules[dep] = None  # None wins (all exports)
                else:
                    dep_modules[dep] = list(set(dep_modules[dep]) | set(names))

        # Class macros: triggered by records carrying pending_macros.
        for record in module.all_records():
            if not record.pending_macros:
                continue
            for qname, _kwargs in record.pending_macros:
                mod_name = qname.rsplit(".", 1)[0] if "." in qname else ""
                _merge(mod_name)

        # Builder-trace macros: expanded later (during body analysis), so
        # there's no equivalent of pending_macros to inspect here. Use the
        # import set as a proxy -- if this module imports a module that
        # has any @builder_macro classes registered, eagerly bring its
        # deps into macro_ns so synthesized code can reference them.
        # Walks re-export chains via ModuleInfo.module_attributes so
        # `from utils import ArgumentParser` (where utils re-exports
        # from argparse) pulls argparse's deps into main's macro_ns.
        builder_macro_modules = macro_reg.builder_macro_modules()
        for imported, names in module.imports.items():
            if imported in builder_macro_modules:
                _merge(imported)
                continue
            if not isinstance(names, set):
                continue
            for original_name, _local in names:
                ult = self._resolve_builder_macro_chain(imported, original_name)
                if ult is not None and ult in builder_macro_modules:
                    _merge(ult)

        if not dep_modules:
            return

        self.ctx.macro_dep_modules = set(dep_modules.keys())

        # Bind exports from each dep module into macro_ns
        for dep_mod_name, name_filter in dep_modules.items():
            module_info = self.ctx.registry.get_module(dep_mod_name)
            if module_info is None:
                continue

            # Bind the module name itself so synthesized code can use
            # the qualified form (e.g. ``sys.argv`` / ``tpy.copy``).
            # Module attribute access then resolves through ModuleInfo
            # without polluting the user's namespace with every export.
            if name_filter is None and dep_mod_name not in self.ctx.macro_ns:
                self.ctx.macro_ns.bind_module(dep_mod_name)

            # Macro-dep symbols flow into the consumer's per-module
            # attribute table as imports so the re-export emit picks
            # them up (the macro-expanded code references these names,
            # so the consumer's `.hpp` needs to alias them in its
            # namespace just like any other `from M import X`).
            if module_info.records:
                for name, record_info in module_info.records.items():
                    if name_filter is not None and name not in name_filter:
                        continue
                    if self.ctx.registry.get_record(name) is None:
                        self.ctx.registry.register_record(record_info, name)
                    self.ctx.macro_ns.bind_imported_name(name, dep_mod_name, name)
                    self.ctx.imported_names.setdefault(name, (dep_mod_name, name))
                    install_binding(
                        self.ctx.module_attributes, name,
                        SymbolKind.RECORD, record_info,
                        defining_module=(record_info.defining_module or dep_mod_name),
                        canonical_name=record_info.name,
                    )

            if module_info.functions:
                for name, func_infos in module_info.functions.items():
                    if name_filter is not None and name not in name_filter:
                        continue
                    is_special = func_infos and func_infos[0].special_handling
                    if not is_special:
                        if self.ctx.registry.get_function(name) is None:
                            self.ctx.registry.register_function_group(name, func_infos)
                    self.ctx.macro_ns.bind_imported_name(name, dep_mod_name, name)
                    self.ctx.imported_names.setdefault(name, (dep_mod_name, name))
                    ult_mod = (func_infos[0].originating_module
                               if func_infos else None) or dep_mod_name
                    ult_name = func_infos[0].name if func_infos else name
                    install_binding(
                        self.ctx.module_attributes, name,
                        SymbolKind.FUNCTION, func_infos,
                        defining_module=ult_mod, canonical_name=ult_name,
                    )

            if module_info.enums:
                for name, enum_type in module_info.enums.items():
                    if name_filter is not None and name not in name_filter:
                        continue
                    if self.ctx.registry.get_enum(name) is None:
                        self.ctx.registry.register_enum(enum_type, name)
                    self.ctx.macro_ns.bind_enum(enum_type, name=name)
                    self.ctx.imported_names.setdefault(name, (dep_mod_name, name))
                    einfo = enum_info_of(enum_type)
                    ult_mod = (einfo.module_name if einfo and einfo.module_name
                               else dep_mod_name)
                    install_binding(
                        self.ctx.module_attributes, name,
                        SymbolKind.ENUM, enum_type,
                        defining_module=ult_mod, canonical_name=enum_type.name,
                    )


def close_component(
    members: Sequence[tuple[SemanticAnalyzer, TpyModule]],
    errors_in: Callable[[int], AbstractContextManager] | None = None,
) -> None:
    """Close an import component: each step runs for every member before
    the next step starts, so every member is expanded and its expanded
    facts published (the `expanded` seal) before any member's module-level
    statements or bodies are analyzed."""
    scope = errors_in or (lambda _i: nullcontext())
    names = frozenset(analyzer.ctx.module_name for analyzer, _ in members)
    # An import cycle's defaults, a stage at a time over every member: the
    # fields own the defaults a dataclass `__init__` in any member reads.
    for stage in DefaultStage:
        for i, (analyzer, module) in enumerate(members):
            with scope(i):
                analyzer.resolve_waiting_defaults(
                    names - {analyzer.ctx.module_name}, stage)
    for i, (analyzer, module) in enumerate(members):
        with scope(i):
            analyzer.close_prerequisites(
                module, names - {analyzer.ctx.module_name})
    for step in (SemanticAnalyzer.expand_bodies,
                 SemanticAnalyzer.publish_body_facts,
                 SemanticAnalyzer.analyze_module_level):
        for i, (analyzer, module) in enumerate(members):
            with scope(i):
                step(analyzer, module)


def analyze_component_bodies(
    members: Sequence[tuple[SemanticAnalyzer, TpyModule]],
    errors_in: Callable[[int], AbstractContextManager] | None = None,
) -> None:
    """Analyze the bodies of one import component and settle its facts.

    A fact that is final only once a SET of bodies is analyzed -- a callee's
    return borrow, the frame-close verdict, the call-graph mutation facts --
    is settled after every member's bodies, so a call into a cycle peer
    never reads an unanalyzed callee. A module outside a cycle is a
    one-module component. `errors_in(i)` wraps the work done for member i,
    so the caller can attribute a SemanticError to its module.
    """
    scope = errors_in or (lambda _i: nullcontext())
    analyzers = [analyzer for analyzer, _ in members]
    for i, (analyzer, module) in enumerate(members):
        with scope(i):
            analyzer.prepare_bodies(module)
    for i, (analyzer, module) in enumerate(members):
        with scope(i):
            analyzer.analyze_body_passes(module)
    for i, analyzer in enumerate(analyzers):
        with scope(i):
            analyzer.settle_body_facts()
    # One fixpoint over the whole component: deciding a member alone reads
    # an undecided peer frame as "runs user code" and never reconsiders it.
    display = {a.ctx.module_name: a.ctx.cpp_module_name for a in analyzers}
    decide_frame_close(
        [analyzer.ctx for analyzer in analyzers],
        [fi for analyzer in analyzers for fi in analyzer.ctx.frame_close_fis],
        [fi for analyzer, module in members
         for fi in analyzer._resumable_function_infos(module)],
        lambda fi: seal_instance(Seal.BODIES, fi.originating_module or "?",
                                 display.get(fi.originating_module, "?")))
    for analyzer in analyzers:
        analyzer._advance_phase(PHASE_EXPANDED, PHASE_ANALYZE_BODIES)
    SemanticAnalyzer._propagate_mutation_facts(analyzers)
    for i, (analyzer, module) in enumerate(members):
        with scope(i):
            analyzer.publish_phase2_facts(module)
    # After the @auto_readonly facts: a loop
    # binding's constness reads the final facts of every callee it reaches.
    for analyzer in analyzers:
        ctx = analyzer.ctx
        resolve_loop_bindings(ctx.loop_binders, ctx.binding_writes,
                              ctx.binding_edges)
    if ASSERT_CALL_BINDINGS:
        for analyzer, module in members:
            check_module_call_bindings(analyzer.type_ops, module)
