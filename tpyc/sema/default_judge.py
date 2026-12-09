"""Field and parameter defaults judged by the expression analyzer.

A written default is one compile-time constant: the ordinary analyzer
judges it once, in the scope it is written in, before any declaration or
call reads it (`TypeRegistrar.judge_owner`), and every use -- the field
initializer, the C++ default argument, an overload copy, a dataclass
`__init__`, a keyword-filled call -- reads that one judgment
(`DefaultDecl.judged`) at its own slot.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Callable, Iterator

from ..coercions import CoercionContext, int_payload
from ..diagnostics import Scope, SemanticError
from ..facts import Seal, at_seal, provides, seal_instance
from ..identity_map import IdentityMap
from ..type_def_registry import float_traits_of
from ..namespace import ConstantKind, Namespace
from ..parse import (
    TpyAssign, TpyBinOp, TpyBoolLiteral, TpyBytesLiteral, TpyCall, TpyCoerce,
    TpyExpr, TpyFieldAccess, TpyFloatLiteral, TpyFunction, TpyIntLiteral,
    TpyMethodCall, TpyName, TpyNoneLiteral, TpyRecord, TpyStrLiteral,
    TpyTypeParamConstruct, TpyUnaryOp, TpyVarDecl,
)
from ..parse.nodes import NON_CONSTANT_DEFAULT_MSG, name_path
from ..typesys import (DefaultDecl, DefaultLanding, FunctionInfo, IntLiteralType,
                       JudgedDefault,
                       SlotKind, TpyType, VoidType, contains_type_param,
                       judged_of, unwrap_qualifiers, unwrap_readonly)
from ..value_category import peel_coerce
from .landings import (Boundary, binding_boundary, default_boundary,
                       peek_member)
from .literal_utils import (NO_VALUE, constant_value, is_char_literal_init,
                            lands_in)

if TYPE_CHECKING:
    from ..parse import SourceLocation
    from .analyzer import SemanticAnalyzer


NON_CONSTANT_FIELD_DEFAULT_MSG = (
    "Default field value must be a constant expression "
    "(literal, None, fixed-int constructor like int32(5), an enum member "
    "like Color.RED, or a Final[T] constant)")


def non_constant_default_message(noun: str) -> str:
    """The refusal of a default that is no compile-time constant, for a
    `field` or a `parameter`."""
    return (NON_CONSTANT_FIELD_DEFAULT_MSG if noun == "field"
            else NON_CONSTANT_DEFAULT_MSG)


def prefilter(expr: TpyExpr, noun: str) -> None:
    """Refuse a default whose shape no constant has, before anything
    resolves it: a literal, a name or dotted name, a unary or binary
    operator over such operands, or a call whose callee is a name or a
    dotted name; anything else (a list, a dict, a call on a call's
    result) is refused with the constant text."""
    if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
                         TpyStrLiteral, TpyBytesLiteral, TpyNoneLiteral,
                         TpyName, TpyTypeParamConstruct)):
        return
    if isinstance(expr, TpyFieldAccess) and name_path(expr) is not None:
        return
    if isinstance(expr, TpyUnaryOp):
        prefilter(expr.operand, noun)
        return
    if isinstance(expr, TpyBinOp):
        prefilter(expr.left, noun)
        prefilter(expr.right, noun)
        return
    callee = (expr.func if isinstance(expr, TpyCall)
              else expr.obj if isinstance(expr, TpyMethodCall) else None)
    if (callee is not None and name_path(callee) is not None
            and expr.double_star_unpack is None
            and expr.subscript_callee is None):
        for arg in (*expr.args, *expr.kwargs.values()):
            prefilter(arg, noun)
        return
    raise SemanticError(non_constant_default_message(noun), expr.loc)


class DefaultJudge:
    """Judges written defaults with the analyzer's statement and
    expression analysis, in a constant context of their own."""

    def __init__(self, analyzer: 'SemanticAnalyzer',
                 fill: 'Callable[..., TpyExpr]',
                 materialize: 'Callable[..., TpyExpr]') -> None:
        self.analyzer = analyzer
        self.ctx = analyzer.ctx
        # `calls.filled_default` and `calls.materialized_default`, which
        # this module's importers precede.
        self.fill = fill
        self.materialize = materialize
        # `check_at`'s verdicts, per (declaration, slot, wording): None
        # where the slot takes the default, else its refusal.
        self._verdicts: dict[tuple[object, ...], SemanticError | None] = {}

    @provides(DefaultDecl.judged)
    def publish(self, decl: DefaultDecl, judged: JudgedDefault) -> None:
        ctx = self.ctx
        with at_seal(seal_instance(Seal.BODIES, ctx.module_name,
                                   ctx.cpp_module_name)):
            DefaultDecl.judged.publish(decl, judged)

    def analyze(self, default: TpyExpr, slot: TpyType | None, *, noun: str,
                name: str, loc: object,
                scope_record: str | None) -> JudgedDefault:
        """Analyze resolved default `default` as its filled copy, every leaf
        the referent it names where written (`filled_default`), at `slot`
        (None: a generic slot, the value alone) in a constant context of its
        own, and fold it; refused with the constant text when it folds to no
        constant (a `default_factory` call, a fresh value per construction,
        is taken as it is)."""
        ctx = self.ctx
        stmts = self.analyzer.stmts
        saved_func, saved_probe = ctx.func, ctx.probe_slot
        self.analyzer._enter_constant_context()
        try:
            # A leaf keeps its spelling where the module scope binds it to
            # the referent the default names, so a diagnostic names it as
            # written; any other leaf is a stamped read.
            filled = self.fill(default, default.loc, ctx)
            _slot, _init, init_type, _reads = stmts.analyze_constant_init(
                filled, lambda: slot, ConstantKind.FINAL,
                label=f"Default {noun} value", at=_loc_of(filled, loc),
                coerce_label=f"{noun} '{name}'",
                # Its landing is the copy's, dropped with this context: each
                # slot lands its own (`land_param`, `land_field`).
                boundary=default_boundary(filled),
                scope_record=scope_record, validate=False)
            value, ref = constant_value(filled, ctx.get_expr_type,
                                        ctx.constant_ref_value)
        finally:
            ctx.func, ctx.probe_slot = saved_func, saved_probe
        decl = default.default_decl
        if decl is not None and decl.factory:
            return JudgedDefault(init_type, factory=True)
        if value is NO_VALUE and ref is None:
            raise SemanticError(non_constant_default_message(noun),
                                _loc_of(filled, loc))
        ref_class = ref_type = None
        if ref is not None:
            ref_type = ctx.get_expr_type(ref)
            if ref is not peel_coerce(filled):
                ref_class = ctx.get_expr_type(peel_coerce(filled))
        return JudgedDefault(init_type, value, ref, ref_type, ref_class)


    # -- each slot a default fills, analyzed as the same value written there

    def land_param(self, default: TpyExpr, slot: TpyType, *, noun: str,
                   name: str, callee: 'FunctionInfo', index: int) -> None:
        """Analyze default `default` at parameter `index` of `callee`, of
        type `slot`, as the same value passed as an explicit argument
        there, and keep the analyzed argument with the slot
        (`DefaultLandings`, keyed by the callee's body)."""
        if self._landed_constructs(default, slot, SlotKind.PARAM,
                                   param_owner(callee), index):
            return
        with self._slot_analysis():
            node = self._materialized(default)
            init = self._as_argument(node, slot, f"{noun} '{name}'")
            self._refuse_unheld_constant(
                default, init, default_boundary(node), f"{noun} '{name}'",
                non_constant_default_message(noun))
        self._store(SlotKind.PARAM, param_owner(callee), index,
                    DefaultLanding(SlotKind.PARAM, slot, init, node,
                                   self.ctx.module_name, default,
                                   callee=callee, index=index))

    def land_value(self, default: TpyExpr, *,
                   callee: 'FunctionInfo | None' = None, index: int = -1,
                   record: 'TpyRecord | None' = None,
                   field_name: str = "") -> None:
        """Analyze default `default` of a slot whose type names a type
        parameter -- parameter `index` of `callee`, field `field_name` of
        class `record` -- at its own judged type, as an argument of that
        type: a generic declaration spells the value itself, which each
        instantiation converts (BUGS.md#generic-t-default-spelling)."""
        judged = judged_of(default)
        assert judged is not None and judged.type is not None
        slot = unwrap_readonly(judged.type)
        with self._slot_analysis():
            node = self._materialized(default)
            init = self._as_argument(node, slot, "default")
        landing = DefaultLanding(
            SlotKind.PARAM, slot, init, node, self.ctx.module_name, default,
            callee=callee, index=index,
            record=record.name if record is not None else None,
            init_owned=(record is not None
                        and self._init_owned(default, record)))
        if record is not None:
            info = self.ctx.registry.get_record(record.name)
            assert info is not None, record.name
            self._store(SlotKind.FIELD, info, field_name, landing)
        else:
            assert callee is not None
            self._store(SlotKind.PARAM, param_owner(callee), index, landing)

    def land_field(self, default: TpyExpr, slot: TpyType, *,
                   record: TpyRecord, name: str) -> None:
        """Analyze field default `default` of field `name` of `record` as
        its storage twin, the statement `self.<name> = <default>` in a
        constructor of the class -- a one-statement `__init__` with `self`
        bound as a constructor binds it -- and keep the analyzed
        assignment with the field. A one-character literal at a `char`
        field is the character, as at a `char` local or argument
        (`is_char_literal_init`)."""
        ctx = self.ctx
        info = ctx.registry.get_record(record.name)
        assert info is not None, record.name
        if self._landed_constructs(default, slot, SlotKind.FIELD, info, name):
            return
        judged = judged_of(default)
        if (judged is not None and judged.type is not None
                and judged.ref is None and isinstance(judged.value, str)
                and is_char_literal_init(unwrap_qualifiers(slot),
                                         judged.type,
                                         TpyStrLiteral(judged.value))):
            with self._slot_analysis():
                node = self._materialized(default)
                self.analyzer.stmts.expr.analyze_at_slot(
                    node, slot, CoercionContext.ASSIGN)
            self._store(SlotKind.FIELD, info, name, DefaultLanding(
                SlotKind.FIELD, slot, node, node, ctx.module_name, default,
                record=record.name))
            return
        loc = default.loc
        carrier = TpyFunction(name="__init__", params=[],
                              return_type=VoidType(), body=[],
                              is_method=True, loc=loc)
        # The class's own `__init__`, for the write rules: a frozen
        # dataclass, a value type, a readonly field take a write there.
        with self._slot_analysis(), ctx.record_scope(record):
            ctx.func.current_function = carrier
            ctx.func.body_root = carrier
            scope = Scope(parent=ctx.global_scope)
            ns = Namespace(parent=ctx.global_ns)
            ctx.func.current_scope = scope
            ctx.func.current_ns = ns
            self.analyzer.bind_receiver(carrier, record, scope, ns)
            # Materialized in the carrier's scope: a module variable its
            # `self` shadows is a stamped read.
            node = self._materialized(default)
            carrier.body.append(TpyAssign(
                target=TpyFieldAccess(obj=TpyName("self", loc=loc),
                                      field=name, loc=loc),
                value=node, loc=loc))
            self.analyzer.stmts._prescan_and_analyze_body(carrier, [],
                                                          scope, ns)
            analyzed = carrier.body[0]
            assert isinstance(analyzed, TpyAssign), type(analyzed)
            self._refuse_unheld_constant(
                default, analyzed.value, binding_boundary(analyzed),
                f"field '{name}'", non_constant_default_message("field"))
        self._store(SlotKind.FIELD, info, name, DefaultLanding(
            SlotKind.FIELD, slot, analyzed, node, ctx.module_name, default,
            record=record.name,
            init_owned=self._init_owned(default, record)))

    @staticmethod
    def _init_owned(default: TpyExpr, record: TpyRecord) -> bool:
        """Whether a user-written `__init__` of `record` owns field default
        `default`'s factory: CPython's dataclass runs a `default_factory`
        only in the `__init__` it synthesizes."""
        judged = judged_of(default)
        init = record.init_method
        return (judged is not None and judged.factory
                and init is not None and not init.is_macro_generated)

    def land_glue(self, default: TpyExpr, local: TpyType, *,
                  name: str, owner: object, index: int) -> None:
        """Analyze default `default` of an `@export` parameter `name` --
        parameter `index` of the exported declaration `owner` (its body, or
        a bodiless constructor's class) -- as the value of the glue's owned
        boundary local of type `local`, and keep the analyzed declaration
        with the glue slot."""
        if self._landed_constructs(default, local, SlotKind.GLUE, owner,
                                   index):
            return
        with self._slot_analysis():
            node = self._materialized(default)
            # Named by no identifier: the local binds nothing the default's
            # scope reads (a module constant named like the parameter).
            decl = TpyVarDecl("<glue>", local, node, loc=default.loc)
            _slot, init, _t, _reads = self.analyzer.stmts.analyze_constant_init(
                node, lambda: local, ConstantKind.FINAL,
                label="Default parameter value", at=default.loc,
                coerce_label=f"parameter '{name}'",
                boundary=binding_boundary(decl), validate=False)
            decl.init = init
            self._refuse_unheld_constant(
                default, init, binding_boundary(decl), f"parameter '{name}'",
                non_constant_default_message("parameter"))
        self._store(SlotKind.GLUE, owner, index, DefaultLanding(
            SlotKind.GLUE, local, decl, node, self.ctx.module_name, default))

    def _landed_constructs(self, default: TpyExpr, slot: TpyType,
                           role: SlotKind, owner: object, key: object) -> bool:
        """Keep the slot of a `T()` default, and say whether `default` is
        one: each instantiation constructs its own, no twin analyzed
        here."""
        judged = judged_of(default)
        if judged is None or not judged.constructs:
            return False
        self._store(role, owner, key, DefaultLanding(
            role, slot, None, default, self.ctx.module_name, default,
            constructs=True))
        return True

    def check_at(self, default: TpyExpr, slot: TpyType, what: str, *,
                 unheld: str) -> None:
        """Whether default `default` takes a slot of type `slot` it is not
        landed at (a type parameter's, bound at a call or a formed generic
        class): the analysis its explicit argument there meets and the
        landing's verdict on it (`_refuse_unheld_constant`), in a trial
        whose state is discarded whole; raises its refusal, worded for
        `what`, and `unheld` for a constant read whose value the slot does
        not hold. The verdict is kept per default and slot."""
        judged = judged_of(default)
        if judged is None or judged.type is None or judged.constructs:
            return
        key = (default.default_decl, slot, what, unheld)
        refusal = self._verdicts.get(key, _UNASKED)
        if refusal is _UNASKED:
            refusal = None
            try:
                # The trial outside: its exit drops the diagnostics the
                # analysis reported, which the slot's scope raises first.
                with self.ctx.trial_scope(), self._slot_analysis(query=True):
                    node = self._materialized(default)
                    init = self._as_argument(node, slot, what)
                    self._refuse_unheld_constant(
                        default, init, default_boundary(node), what, unheld)
            except SemanticError as e:
                refusal = e
            self._verdicts[key] = refusal
        if refusal is not None:
            raise SemanticError(refusal.message, refusal.loc,
                                refusal.filename)

    def takes(self, default: TpyExpr, slot: TpyType) -> bool:
        """`check_at` as a predicate."""
        try:
            self.check_at(default, slot, "default", unheld="")
        except SemanticError:
            return False
        return True

    def _materialized(self, default: TpyExpr) -> TpyExpr:
        """The default's node for a declaration's slot, at its own loc
        (`materialized_default`), read in the scope being analyzed."""
        return self.materialize(default, default.loc, self.ctx)

    def _store(self, role: SlotKind, owner: object, key: object,
               landing: DefaultLanding) -> None:
        self.ctx.default_landings.put(role, owner, key, landing)

    @contextmanager
    def _slot_analysis(self, *, query: bool = False) -> Iterator[None]:
        """A default's analysis at one slot: in a function state of its own
        (`default_check_scope`), in a constant context reading the module's
        bindings."""
        ctx = self.ctx
        saved_func, saved_probe = ctx.func, ctx.probe_slot
        try:
            with ctx.default_check_scope(query=query):
                self.analyzer._enter_constant_context()
                yield
                if not query:
                    # Settled as a body is at its end: its pending types
                    # (an empty `list()` takes the slot's element type),
                    # then the reads its ownership settles and the record
                    # of a fresh value (a factory's call) an owning slot
                    # took. Its landings publish where the declaration
                    # decides (`default_check_scope`), not at the settle.
                    self.analyzer.deduction.resolve_all()
                    fs = ctx.func
                    # The settle publishes the body's union landings into
                    # the module's table, and has no other target: a
                    # default's are held aside over it.
                    landings, fs.union_landings = (fs.union_landings,
                                                   IdentityMap())
                    self.analyzer.compat.settle_owning_reads([])
                    fs.union_landings = landings
        finally:
            ctx.func, ctx.probe_slot = saved_func, saved_probe

    def _as_argument(self, node: TpyExpr, slot: TpyType,
                     label: str) -> TpyExpr:
        """`node` analyzed and converted as an argument at a parameter of
        type `slot`."""
        t = self.analyzer.stmts.expr.analyze_at_slot(node, slot,
                                                     CoercionContext.ARG)
        if is_char_literal_init(unwrap_qualifiers(slot), t, node):
            return node
        return self.analyzer.compat.coerce_expr(
            node, unwrap_readonly(t), slot, label,
            coercion_ctx=CoercionContext.ARG,
            boundary=default_boundary(node))

    def _refuse_unheld_constant(self, default: TpyExpr, analyzed: TpyExpr,
                                boundary: 'Boundary | None', what: str,
                                unheld: str) -> None:
        """A default is a compile-time constant: where its twin converts
        the value with a check at run time (a constant narrowed into a
        fixed-width slot), the check is the default's own, made here on its
        folded value against the member the conversion lands in -- the
        union member the analysis landed at `boundary`, an optional's
        payload (`int_payload`), as the render reads them -- and refused
        with `unheld` for a constant read the member does not hold
        (`_refuse_value`). A default with no folded value and no constant
        read (a factory's call) has no value to check: its twin's check at
        run time stands."""
        judged = judged_of(default)
        if judged is not None and not judged.has_value and judged.ref is None:
            return
        node = analyzed
        while isinstance(node, TpyCoerce):
            if node.coercion.narrows_checked:
                member = peek_member(self.ctx.func.union_landings, boundary)
                self._refuse_value(
                    default, int_payload(member or node.expected_type),
                    what, unheld)
            elif (judged is not None and judged.has_value
                  and isinstance(judged.value, int)
                  and not isinstance(judged.value, bool)
                  and float_traits_of(
                      int_payload(node.expected_type)) is not None):
                # An int a float class holds no finite value of (beyond
                # the double range) is no constant there.
                self._refuse_value(default, int_payload(node.expected_type),
                                   what, unheld)
            node = node.expr

    def _refuse_value(self, default: TpyExpr, target: TpyType, what: str,
                      unheld: str) -> None:
        """Refuse a default whose folded value does not land in numeric
        slot `target`: a constant read's with `unheld` (or one with no
        folded value), a folded number's with the slot's range check, as
        the literal written there meets it."""
        judged = judged_of(default)
        target = unwrap_qualifiers(target)
        if (judged is not None and judged.has_value
                and lands_in(judged.value, target) is not NO_VALUE):
            return
        if (judged is not None and judged.ref is None
                and isinstance(judged.value, int)
                and not isinstance(judged.value, bool)):
            self.analyzer.compat.check_type_compatible(
                IntLiteralType(judged.value), target, what, default.loc)
        raise SemanticError(unheld, default.loc)


_UNASKED = object()


def param_owner(callee: 'FunctionInfo') -> object:
    """The key a parameter slot of `callee` is stored by: the body its
    declaration renders."""
    assert callee.body is not None, callee.name
    return callee.body


def _loc_of(expr: TpyExpr, loc: object) -> 'SourceLocation | None':
    return expr.loc if expr.loc is not None else loc  # type: ignore[return-value]


def generic_slot(slot: TpyType | None) -> bool:
    """A slot no concrete type decides here: none, or one naming a type
    parameter (judged at instantiation)."""
    return slot is None or contains_type_param(unwrap_readonly(slot))
