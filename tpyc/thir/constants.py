"""THIR lowering for the two NON-BODY constant positions in the skeleton:
a class constant's default and a `Final` global's initializer.

These are not bodies -- they have no statements, no scope, and no flush
point -- but they render through the SAME expression dispatch every body
uses, and the domain includes overflow-checked arithmetic
(`::tpy::mul_check<int32_t>(BASE, 2)`). A dedicated constant renderer
would therefore be a second copy of the arithmetic renderer, so the
position routes through the ordinary `_lower_expr` arms instead, seeded
with the only scope a constant can see: the other compile-time constants
sema admitted as reads (`SemanticContext.constant_reads`), which render
bare at namespace and class scope alike.

Sits above `lower/` and `emit.py` rather than inside either: it is the one
seam that both lowers and emits, which the `lower/` layering forbids.
"""

from __future__ import annotations

import contextlib
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING, Callable, Mapping

from ..codegen_cpp.context import CondRegion
from ..namespace import BindingKind
from ..parse.nodes import (
    TpyAssign, TpyBytesLiteral, TpyCall, TpyExpr, TpyFieldAccess,
    TpyFunction, TpyMethodCall, TpyName, TpyStrLiteral, TpyTupleLiteral, TpyVarDecl,
    walk_expr_tree,
)
from ..placement import EMPTY_PLACEMENT
from ..sema.call_lends import Retention
from ..sema.landings import default_boundary, peek_member
from ..sema.registration import receiver_self_type
from ..type_def_registry import (enum_info_of, is_bytes_view_type,
                                 is_str_view_type)
from ..typesys import (DefaultLanding, OptionalType, OwnType, SlotKind,
                       is_any_bytes_type, is_any_str_type, per_call_judged,
                       qualify_shadowed_nominals,
                       TpyType, TupleType, VoidType, unwrap_own,
                       unwrap_qualifiers, unwrap_readonly,
                       wrapper_default_temporary)
from ..value_category import peel_coerce
from .emit import _EmitState, _emit_expr
from .faces import discarded_witnesses
from .nodes import (Form, THIRClassConstant, THIREnumMember, THIRExpr,
                    THIRFormConvert, THIRNode, THIRStrLiteral, THIRVarDecl,
                    mapped_node)
from .module import LoweredConstant, lowered_constant
from .reject import ThirUnsupported, _strict_error, internal_error, note
from .lower import bindings
from .lower.context import SlotConstruct, _ExprUse, _LowerCtx
from .lower.convert import _view_copied_owner, land_paths, trait_none
from .lower.checks import _plain_call_arg_ok, _record_method_arg_ok
from .lower.expressions import (
    _frame_taken,
    _free_arg_body_facts,
    _record_ctor_arg_supported,
    _self_capture_cpp,
    converted_arg,
    _literal_at_slot,
    _lower_call_arg,
    _lower_char_targeted,
    _lower_container_elem,
    _lower_tuple_literal,
    _slot_literal_retype,
)
from .lower.field_write import _field_slot, lower_member_init_value
from .lower.functions import _seed_imported_globals
from .lower.predicates import (_class_constant_cpp, _enum_member_cpp,
                               _readonly_global_type, _type_family_tag,
                               _value_tuple_global)
from .lower.statements import _lower_stmt
from .param_contract import frame_captured, param_const

if TYPE_CHECKING:
    from ..parse.nodes import SourceLocation
    from ..sema.analyzer import SemanticAnalyzer


def final_global_scope(analyzer, final_names) -> 'dict[str, TpyType]':
    """The module's `Final` globals as a bare-reading constant scope.

    A constant initializer may read the module's earlier `Final`s by name
    (`SemanticContext.constant_reads`), and a `Final` lives at namespace
    scope as a plain `const T` -- so every read renders bare, like the
    read-only value globals a function body seeds."""
    scope: dict[str, TpyType] = {}
    for name in final_names:
        gt = analyzer.ctx.global_scope.lookup(name)
        if gt is None:
            nb = analyzer.global_ns.lookup_local(name)
            gt = (nb.type if nb is not None
                  and nb.kind is BindingKind.VARIABLE else None)
        add_constant_scope_entry(scope, name, gt, analyzer)
    return scope


def add_constant_scope_entry(scope: 'dict[str, TpyType]', name: str,
                             declared: 'TpyType | None', analyzer) -> None:
    """Admit one constant name into a constant scope, gated by the same
    family predicate a read-only global read is gated by -- a name outside
    it has no verified bare-read render, so leaving it out makes a
    referencing initializer reject rather than diverge."""
    st = _readonly_global_type(declared, analyzer)
    if st is not None:
        scope[name] = st


class _ConstPositionSink:
    """The temp sink and one module-cumulative counter of a CONSTANT position.

    A namespace-scope initializer has no statement above it to flush into,
    so a construct needing a `__tmp_N` declaration rejects at the allocation
    rather than emitting a reference to a declaration that never lands. The
    hidden-name streams carry no such constraint, so they just count; one
    instance per stream keeps each numbering independent, as a body's do."""

    def __init__(self) -> None:
        self._n = 0

    def _no_scope(self, *args, **kwargs):
        raise ThirUnsupported("const.needs_statement_scope")

    # Every request of a body's temp sink (`emit.TempSink`) that declares,
    # names or reads a statement-scoped value, or renders a statement
    # expression: a namespace-scope initializer is one expression.
    create = _no_scope
    declare_named = _no_scope
    declare_named_auto = _no_scope
    argument = _no_scope
    read = _no_scope
    select_slot = _no_scope
    name_read = _no_scope
    statement_block = _no_scope
    statement_expression = _no_scope
    eager = _no_scope

    @contextlib.contextmanager
    def conditional_region(self):
        # Entered by every short-circuit operand render, not only an
        # allocating one -- and nothing can bank here, since `create`
        # rejects, so the region always closes with an empty prefix.
        yield CondRegion()

    def checkpoint(self) -> tuple[int, int]:
        return (0, 0)

    def has_pending_since(self, checkpoint) -> bool:
        return False

    def has_named_since(self, checkpoint) -> bool:
        return False

    def flush_since(self, out, checkpoint, indent: str) -> None:
        ...

    def flush(self, out, indent: str) -> None:
        ...

    def flush_lines(self) -> list[str]:
        return []

    def next(self) -> int:
        self._n += 1
        return self._n

    def draw(self) -> int:
        n = self._n
        self._n += 1
        return n


def lower_constant_node(expr, target_type: 'TpyType | None', analyzer, *,
                        const_scope: 'dict[str, TpyType]',
                        render_type=None,
                        render_resolve=None,
                        qualify: 'Callable[[str, str], str] | None' = None
                        ) -> 'LoweredConstant | None':
    """Lower one compile-time-constant initializer through THIR, or None
    when it does not lower -- the caller turns that into a reject. A
    constant position has no statement to flush a temporary into, so an
    initializer whose emission would need one does not lower either
    (`const.needs_statement_scope`).

    `const_scope` is the bare-reading constant names visible here (sibling
    `Final` globals, and for a class constant the earlier constants of the
    same class body) mapped to their declared types -- the mirror of a
    function body's read-only global seeding, which is the only scope a
    constant initializer can reference. `qualify` spells a module
    constant a class constant reads (its module and name) by its qualified
    name.
    """
    carrier = TpyFunction(name="__tpy_const", params=[],
                          return_type=VoidType(), body=[])
    lc = _LowerCtx(carrier, analyzer, render_type,
                   render_resolve=render_resolve,
                   placement=EMPTY_PLACEMENT)
    declared = dict(const_scope)
    lc.prescan.global_readonly = frozenset(const_scope)
    bindings.plan_and_install(lc, [], declared, const_scope=True)
    try:
        node = _lower_constant_expr(expr, target_type, lc, declared)
        lowered = lowered_constant(
            node, (_module_constant_reads(expr, qualify)
                   if qualify is not None else {}))
        _check_emits_in_place(lowered)
        return lowered
    except ThirUnsupported as ex:
        note(ex.reason, ex.loc, ex.message)
        return None


def _const_state(name_cpp: 'Mapping[str, str]',
                 slot_cpp: 'str | None' = None) -> _EmitState:
    return _EmitState(name_cpp=dict(name_cpp), slot_cpp=slot_cpp,
                      temps=_ConstPositionSink(),
                      with_counter=_ConstPositionSink(),
                      try_counter=_ConstPositionSink(),
                      finally_guard_counter=_ConstPositionSink())


def _check_emits_in_place(lowered: 'LoweredConstant') -> None:
    """Raise `ThirUnsupported` when `lowered` cannot be printed at a
    constant position (it would declare a temporary, or emission refuses
    it), decided here so the printer never refuses one. The trial's face
    witnesses are dropped: the print records them where it prints."""
    with discarded_witnesses():
        state = _const_state(lowered.name_cpp)
        _emit_expr(lowered.expr, state)
    if state.hoist_lines:
        raise ThirUnsupported("const.needs_statement_scope")


def emit_constant(lowered: 'LoweredConstant',
                  slot_cpp: 'str | None' = None) -> str:
    """Print a constant initializer or a default lowered ahead
    (`lower_constant_node`, `lower_default_node`, `open_none_node`); a
    default's printer gives `slot_cpp`, the type it wrote for the slot."""
    try:
        state = _const_state(lowered.name_cpp, slot_cpp)
        rendered = _emit_expr(lowered.expr, state)
    except ThirUnsupported as ex:
        raise internal_error(
            ex.reason, "a constant lowered ahead failed to print",
            lowered.expr.loc) from None
    if state.hoist_lines:
        raise internal_error(
            "const.needs_statement_scope",
            "a constant lowered ahead needs a statement scope",
            lowered.expr.loc)
    return rendered


def _module_constant_reads(expr, qualify: 'Callable[[str, str], str]'
                           ) -> 'dict[str, str]':
    """The qualified spelling of each module constant a class constant's
    initializer reads, as sema resolved the name
    (`DefaultReferent.module_var`): the class's C++ scope would find an
    inherited, enclosing or later member of the name first."""
    out: dict[str, str] = {}

    def visit(node) -> bool:
        ref = node.default_referent if isinstance(node, TpyName) else None
        if ref is not None and ref.module_var is not None:
            out[node.name] = qualify(*ref.module_var)
        # A macro call's `children()` is its expansion: the names it reads
        # are the expansion's.
        return True

    walk_expr_tree(expr, visit)
    return out


def _lower_constant_expr(expr, target_type: 'TpyType | None',
                         lc: '_LowerCtx', declared: 'dict[str, TpyType]'):
    """Lower the initializer against its DECLARED slot.

    The slot is what makes `A: Final[int] = 100` spell `::tpy::BigInt(100)`
    and `MAX: Final[int32] = 100` spell `100`; a tuple constant needs it for
    the element forms (`std::string_view` vs the owned `std::string` the
    literal's own resolved type would give), and a `Final[char]` needs it for
    the `'A'` character literal a bare str literal would otherwise spell."""
    slot = (unwrap_readonly(target_type)
            if isinstance(target_type, TpyType) else None)
    while (isinstance(expr, (TpyCall, TpyMethodCall))
           and expr.macro_expansion is not None):
        # The general macro arm lowers an expansion target-LESS, which is
        # invisible at a body position (a literal's target is reapplied
        # post-hoc) but not here -- a macro expanding to a tuple literal
        # would spell the literal's own element types. Peeling the expansion
        # up front keeps the declared target on it.
        expr = expr.macro_expansion
    if isinstance(expr, TpyTupleLiteral) and isinstance(slot, TupleType):
        # The tuple-literal arm of `_lower_expr` self-types from the
        # expression, which is the right rule at its own positions but not
        # here -- the declared tuple is the target, and its element types
        # drive the spelling. The family
        # is the constant one (`_value_tuple_global`), which admits the
        # static `std::string_view` element a runtime tuple literal cannot
        # have.
        vt = _value_tuple_global(slot, lc.analyzer)
        if vt is None:
            raise ThirUnsupported("const.tuple_slot")
        return _lower_tuple_literal(expr, vt, lc, declared)
    return _slot_literal_retype(
        _lower_char_targeted(expr, target_type, lc, declared),
        target_type, lc)


def lower_default_node(landing: DefaultLanding,
                       analyzer: 'SemanticAnalyzer', *,
                       const_scope: 'dict[str, TpyType]',
                       name_cpp: 'dict[str, str]',
                       render_type: 'Callable[[TpyType], str]',
                       qualify: 'Callable[[str, str], str]',
                       fallible: bool = False
                       ) -> 'LoweredConstant | None':
    """A default's analyzed twin at its slot (`DefaultJudge.land_*`)
    lowered through the lowering its twin takes: a parameter's as the
    explicit argument (the call-argument lowering), a field's as the
    direct-init member value of `self.f = v` (`lower_member_init_value`),
    an `@export` glue slot's as its boundary local's initializer. Its class
    constants and enum members are spelled from the root namespace
    (`_root_respelled`); a default computed at each call spells all of its
    nominals and fixed-width scalars from there, as a call filling it does
    (`qualify_shadowed_nominals`), since a parameter of the declaration
    could capture any. `const_scope` is the module's `Final` globals it
    reads bare, spelled `name_cpp`; `render_type` renders a type as
    codegen does (a generic class constant's class at the slot); `qualify`
    spells a module's name (its module and name) from the root namespace.
    `fallible`: None, not an error, where the lowering has no expression
    form."""
    per_call = per_call_judged(landing.default)
    with (qualify_shadowed_nominals(scalars=True)
          if per_call else contextlib.nullcontext()):
        result = _lower_default(landing, analyzer, const_scope=const_scope,
                                name_cpp=name_cpp, render_type=render_type,
                                qualify=qualify, fallible=fallible)
    if result is None or not per_call:
        return result
    # Printed later, outside this scope: the root carries the spelling.
    return dc_replace(result, expr=dc_replace(result.expr,
                                              qualified_spelling=True))


def _lower_default(landing: DefaultLanding, analyzer: 'SemanticAnalyzer', *,
                   const_scope: 'dict[str, TpyType]',
                   name_cpp: 'dict[str, str]',
                   render_type: 'Callable[[TpyType], str]',
                   qualify: 'Callable[[str, str], str]',
                   fallible: bool) -> 'LoweredConstant | None':
    declared: dict[str, TpyType] = dict(const_scope)
    # An imported constant reads by its fixed qualified spelling, seeded as
    # a body seeds it.
    name_cpp = dict(name_cpp)
    _seed_imported_globals(analyzer, declared, name_cpp, set(),
                           skip=lambda _n: False)
    node = landing.node
    if landing.kind is SlotKind.FIELD and isinstance(node, TpyAssign):
        info = analyzer.registry.get_record(landing.record)
        declared["self"] = receiver_self_type(info, analyzer.registry)
        carrier = TpyFunction(name="__init__", params=[],
                              return_type=VoidType(),
                              body=[node], is_method=True)
        lc = _LowerCtx(carrier, analyzer, render_type, self_receiver="self",
                       record_name=landing.record,
                       placement=EMPTY_PLACEMENT)
    else:
        carrier = TpyFunction(name="__tpy_const", params=[],
                              return_type=VoidType(),
                              body=[node] if isinstance(node, TpyVarDecl)
                              else [])
        lc = _LowerCtx(carrier, analyzer, render_type,
                       placement=EMPTY_PLACEMENT)
    lc.prescan.global_readonly = frozenset(const_scope)
    try:
        bindings.plan_and_install(lc, list(carrier.body), declared,
                                  const_scope=True)
        if landing.kind is SlotKind.GLUE:
            stmt = _lower_stmt(node, lc, declared)
            if not isinstance(stmt, THIRVarDecl) or stmt.init is None:
                raise ThirUnsupported("const.glue_default")
            lowered = stmt.init
        elif landing.kind is SlotKind.PARAM:
            lowered = _owned_view_literal(_default_argument(
                node, landing, lc, declared), landing.slot, analyzer)
        elif not isinstance(node, TpyAssign):
            # A one-character literal at a `char` field.
            lowered = _lower_char_targeted(node, landing.slot, lc, declared)
        else:
            with bindings.at(lc, node):
                try:
                    lowered = lower_member_init_value(node, lc, declared)
                except ThirUnsupported:
                    lowered = _static_member_init(
                        node, landing.slot, lc, declared)
                    if lowered is None:
                        raise
        lowered = _root_respelled(lowered, node, analyzer, render_type,
                                  qualify)
        result = lowered_constant(lowered, name_cpp)
        _check_emits_in_place(result)
        return result
    except ThirUnsupported as ex:
        if fallible:
            return None
        what = (f"default of field '{node.target.field}'"
                if isinstance(node, TpyAssign) else "default value")
        raise _strict_error("ctor" if landing.kind is SlotKind.FIELD
                            else "function", None, what, landing.source.loc,
                            f"default:{ex.reason}") from None


def open_none_node(ptype: TpyType, *, storage: bool = False,
                   loc: 'SourceLocation | None' = None
                   ) -> 'LoweredConstant | None':
    """A `None` default at a slot whose C++ type depends on a type parameter
    (`convert.open_none_type`): the open slot's None (`trait_none`) -- at a
    field (`storage`) its storage None, at a parameter the None of the slot
    it lands in, which carries no type: its printer gives the one it wrote
    (`emit_constant`). None for any other slot type. Not the call-argument
    lowering `lower_default_node` takes: that builds the None a CALL
    passes, at the callee's parameter as the call instantiates it, where
    this is the declaration's own slot."""
    node = trait_none(ptype, storage=storage, at_slot=True, loc=loc)
    if node is None:
        return None
    return lowered_constant(node, {})


def _default_argument(node: TpyExpr, landing: DefaultLanding,
                      lc: '_LowerCtx', declared: 'dict[str, TpyType]'
                      ) -> 'THIRExpr':
    """A parameter default lowered as its explicit argument is at a call:
    converted at the parameter where its contract classifies it
    (`converted_arg`), else through the call's argument rows once it
    passes the shape gate of the callee's kind -- a constructor's, a
    method's or a free function's, asked with the arguments the call's
    lowering passes it, as its explicit argument meets -- refused with
    that gate's tag."""
    analyzer = lc.analyzer
    boundary = default_boundary(landing.source)
    callee = landing.callee
    # A C++ default argument is evaluated in the caller's full expression,
    # so the wrapper temporary a member value builds lives exactly as the
    # explicit argument's -- except at a frame factory, whose frame keeps
    # the parameter past the statement.
    temps = wrapper_default_temporary(
        landing.slot, landing.source,
        (callee.defaults_module if callee is not None
         else analyzer.ctx.module_name),
        frame=frame_captured(callee))
    routed = converted_arg(node, landing.slot, lc, declared,
                           callee_fi=callee,
                           arg_index=landing.index, boundary=boundary,
                           temps=temps, lifetime_checked=True)
    if routed is not None:
        return routed
    member = peek_member(analyzer.ctx.union_landings, boundary)
    if (callee is not None and callee.body is not None
            and callee.body.is_initializer):
        ok = _record_ctor_arg_supported(
            node, landing.slot, landing.index, callee, lc, declared,
            _ExprUse(allow_temps=temps), retains=Retention.MEASURED,
            member=member)
    elif callee is not None and callee.is_method:
        ok = _record_method_arg_ok(
            node, landing.slot, landing.index, callee, declared, analyzer,
            temps_ok=temps, narrowed=frozenset(lc.narrow.narrowed),
            param_names=lc.prescan.param_names,
            frame_capturing=frame_captured(callee),
            movable_locals=lc.names_with("movable"),
            func_name=getattr(lc.func, "name", None),
            retains=Retention.MEASURED, frame_taken=_frame_taken(node, lc),
            member=member)
    else:
        ok = _plain_call_arg_ok(
            node, landing.slot, declared, analyzer, temps_ok=temps,
            self_capturable=_self_capture_cpp(lc) is not None,
            index=landing.index, overload=callee,
            frame_capturing=frame_captured(callee),
            readonly_target=param_const(callee, landing.index),
            retains=Retention.MEASURED, member=member,
            frame_taken=_frame_taken(node, lc),
            **_free_arg_body_facts(lc, declared))
    if not ok:
        raise ThirUnsupported(
            "call.arg_shape." + _type_family_tag(landing.slot, analyzer))
    return _lower_call_arg(node, landing.slot, lc, declared,
                           boundary=boundary, retention=Retention.MEASURED,
                           callee_fi=callee,
                           arg_index=landing.index)


def _static_member_init(stmt: TpyAssign, slot: TpyType, lc: '_LowerCtx',
                        declared: 'dict[str, TpyType]'
                        ) -> 'THIRExpr | None':
    """A value of static storage the member-init families refuse to store
    as a view -- a literal or a `Final` constant read (`str` at a `StrView`
    or `StrView | None` field, `bytes` at a `BytesView` one) -- built at
    the field's direct-init slot by the literal and element lowering; the
    view of it outlives the object (BUGS.md#field-write-static-view-literal:
    the field write refuses it). Any other shape is None (the reject
    stands): a bytes value at an optional or union view field is built as
    an owned temporary by the element lowering, which the view would
    outlive."""
    value = peel_coerce(stmt.value)
    literal = isinstance(value, (TpyBytesLiteral, TpyStrLiteral))
    if not (literal or value in lc.analyzer.ctx.final_reads):
        return None
    source = unwrap_qualifiers(lc.analyzer.ctx.get_expr_type(value))
    bare = unwrap_qualifiers(slot)
    if is_any_bytes_type(source):
        if not is_bytes_view_type(bare):
            return None
    elif is_any_str_type(source):
        inner = (unwrap_qualifiers(bare.inner)
                 if isinstance(bare, OptionalType) else bare)
        if not is_str_view_type(inner):
            return None
    else:
        return None
    use = _field_slot(stmt, lc, declared, SlotConstruct.DIRECT_INIT)
    if use.dest is None:
        return None
    lowered = (_literal_at_slot(value, use.dest, slot, slot, lc, declared,
                                temps=False, callee_fi=None)
               if literal else None)
    if lowered is None:
        lowered = _lower_container_elem(stmt.value, slot, lc, declared)
    return land_paths(lowered, slot, use.dest.landing or {}, lc.analyzer)


def _root_respelled(lowered: 'THIRExpr', expr: object,
                    analyzer: 'SemanticAnalyzer',
                    render_type: 'Callable[[TpyType], str]',
                    qualify: 'Callable[[str, str], str]') -> 'THIRExpr':
    """Default `lowered` (of sema node `expr`) with every class constant
    and enum member it reads spelled from the root namespace
    (`::tpyapp::m::Box<T>::K`): a declaration's default sits where a
    parameter, an inherited or enclosing member or the glue's outside
    position could capture or miss the in-module spelling. A native
    owner's spelling is its own."""
    spellings: dict[str, str] = {}
    prefix = _module_prefix(analyzer, qualify)

    def visit(e: TpyExpr) -> bool:
        if not isinstance(e, TpyFieldAccess):
            return True
        local = None
        owner = e.class_constant_owner
        if owner is not None and not (owner.is_native and owner.native_name):
            local = _class_constant_cpp(e, analyzer, render_type)
        enum_t = e.enum_member_of
        einfo = enum_info_of(enum_t) if enum_t is not None else None
        if einfo is not None and not (einfo.is_native and einfo.native_name):
            local = _enum_member_cpp(e, analyzer)
        if local is not None and not local.startswith("::"):
            spellings[local] = prefix + local
        return True

    for root in _sema_roots(expr):
        walk_expr_tree(root, visit)
    if not spellings:
        return lowered
    return _respelled(lowered, spellings)


def _module_prefix(analyzer: 'SemanticAnalyzer',
                   qualify: 'Callable[[str, str], str]') -> str:
    """The root-qualified namespace of the module being emitted, with its
    trailing `::` -- what an in-module relative spelling is relative to."""
    placeholder = qualify(analyzer.ctx.cpp_module_name, "x")
    return placeholder[:-1]


def _sema_roots(node: object) -> 'list[TpyExpr]':
    """The expressions of a default twin: an assignment's value, a
    declaration's initializer, else the expression itself."""
    if isinstance(node, TpyAssign):
        return [node.value]
    if isinstance(node, TpyVarDecl):
        return [node.init] if node.init is not None else []
    return [node] if isinstance(node, TpyExpr) else []


def _respelled(node: 'THIRNode', spellings: 'dict[str, str]') -> 'THIRNode':
    """`node` with each class-constant read and enum member whose spelling
    is a key of `spellings` spelled as its value."""
    def respelled(n: 'THIRNode') -> 'THIRNode | None':
        if (isinstance(n, (THIRClassConstant, THIREnumMember))
                and n.cpp in spellings):
            return dc_replace(n, cpp=spellings[n.cpp])
        return None

    return mapped_node(node, respelled)


def _owned_view_literal(lowered: 'THIRExpr', slot: TpyType,
                        analyzer: 'SemanticAnalyzer') -> 'THIRExpr':
    """A `str` literal with an embedded NUL renders as a view
    (`std::string_view{"a\\000b", 3}`), which a copy-initialized owned
    (`Own[str]`) parameter takes from no implicit conversion: the copy the
    view-to-owned conversion spells (BUGS.md#view-to-owned-nul-literal)."""
    if not (isinstance(lowered, THIRStrLiteral) and "\x00" in lowered.value
            and isinstance(slot, OwnType)):
        return lowered
    owner = _view_copied_owner(unwrap_own(slot), SlotConstruct.PASS,
                               analyzer)
    if owner is None:
        return lowered
    return THIRFormConvert(result_type=owner, value=lowered,
                           form=Form.STORAGE, move=False, loc=lowered.loc)

