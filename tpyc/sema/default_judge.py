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
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING, Callable, Iterator

from ..coercions import CoercionContext, int_payload
from ..diagnostics import Scope, SemanticError
from ..facts import Seal, at_seal, provides, seal_instance
from ..identity_map import IdentityMap, IdentitySet
from ..type_def_registry import float_traits_of
from ..namespace import ConstantKind, Namespace
from ..parse import (
    TpyArrayLiteral, TpyAssign, TpyBinOp, TpyBoolLiteral, TpyBytesLiteral,
    TpyCall, TpyCoerce, TpyDictLiteral, TpyExpr, TpyFieldAccess,
    TpyFloatLiteral, TpyIntLiteral, TpyMethodCall, TpyName,
    TpyNoneLiteral, TpyRecord, TpySetLiteral, TpyStrLiteral, TpyTupleLiteral,
    TpyUnaryOp, TpyVarDecl,
)
from ..parse.nodes import (NON_CONSTANT_DEFAULT_MSG, DefaultCallee, name_path,
                           walk_expr_tree)
from ..typesys import (DefaultDecl, DefaultLanding, FunctionInfo,
                       IntLiteralType, JudgedDefault,
                       SlotKind, TpyType, contains_type_param,
                       delegating_default_ctor, judged_of, per_call_default,
                       Loan, loan_class,
                       INT64, resolve_int_literals,
                       unwrap_qualifiers, unwrap_readonly)
from ..value_category import peel_coerce
from .context import ProbeSlot
from .settled import Kind, record_value
from .landings import (Boundary, binding_boundary, default_boundary,
                       peek_member)
from .literal_utils import (NO_VALUE, constant_value, is_char_literal_init,
                            lands_in, numeric_ctor_of)
from .type_join import user_type_name
from .type_ops import VALUE_TYPE_PROTOCOL

if TYPE_CHECKING:
    from ..typesys import RecordInfo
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


# Displays build a reference type: no default's own value (`prefilter`), nor
# any part of a parameter default (`DefaultJudge._not_per_call_shape`).
_DISPLAYS = (TpyArrayLiteral, TpySetLiteral, TpyDictLiteral)
_DISPLAY_NAMES = {TpyArrayLiteral: "list", TpySetLiteral: "set",
                  TpyDictLiteral: "dict"}


def default_parts_copy(expr: TpyExpr,
                       part: 'Callable[[TpyExpr], TpyExpr]'
                       ) -> TpyExpr | None:
    """A copy of composite default `expr` -- a tuple or a display -- with
    each element replaced by `part(element)`; None for any other node (a
    leaf, an operator, a call, an attribute: their walkers' own arms). The
    one table of composites the default walkers (`prefilter`,
    `resolve_default`, `filled_default`) share."""
    if isinstance(expr, (TpyTupleLiteral, TpyArrayLiteral, TpySetLiteral)):
        return dc_replace(expr, elements=[part(e) for e in expr.elements])
    if isinstance(expr, TpyDictLiteral):
        return dc_replace(expr, keys=[part(k) for k in expr.keys],
                          values=[part(v) for v in expr.values])
    return None


def prefilter(expr: TpyExpr, noun: str, *, root: bool = True) -> None:
    """Refuse a default whose shape no value has, before anything resolves
    it: a lambda, a comprehension, a walrus, an `await` / `yield`, a `*` /
    `**` unpack, a call of a call's result or of a subscript, a
    conditional, a subscript, an f-string; a list, dict or set display as
    the default's own value (an operand may be one); a field default's
    attribute of a computed value (`make().K`). Literals, names,
    attributes, operators, tuples and calls whose callee is a name, a
    dotted name or an attribute of a value pass, their operands checked
    alike; a parameter default's attribute of a computed value is
    `DefaultJudge._not_per_call_shape`'s to refuse."""
    def again(e: TpyExpr) -> TpyExpr:
        prefilter(e, noun, root=False)
        return e

    if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
                         TpyStrLiteral, TpyBytesLiteral, TpyNoneLiteral,
                         TpyName)):
        return
    if isinstance(expr, TpyFieldAccess):
        if noun == "field" and name_path(expr.obj) is None:
            # The folder reads a class constant off its receiver's type and
            # would drop the receiver's evaluation.
            raise SemanticError(non_constant_default_message(noun), expr.loc)
        again(expr.obj)
        return
    if isinstance(expr, TpyUnaryOp):
        again(expr.operand)
        return
    if isinstance(expr, TpyBinOp):
        again(expr.left)
        again(expr.right)
        return
    if isinstance(expr, (TpyCall, TpyMethodCall)):
        if (expr.double_star_unpack is None and expr.subscript_callee is None
                and (isinstance(expr, TpyMethodCall)
                     or name_path(expr.func) is not None)):
            if isinstance(expr, TpyMethodCall):
                again(expr.obj)
            for arg in (*expr.args, *expr.kwargs.values()):
                again(arg)
            return
    elif not (root and isinstance(expr, _DISPLAYS)):
        if default_parts_copy(expr, again) is not None:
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
        # The defaults a landing folded to one literal (`materialized_default`).
        self._folds: IdentitySet = IdentitySet()

    @provides(DefaultDecl.judged)
    def publish(self, decl: DefaultDecl, judged: JudgedDefault) -> None:
        ctx = self.ctx
        with at_seal(seal_instance(Seal.BODIES, ctx.module_name,
                                   ctx.cpp_module_name)):
            DefaultDecl.judged.publish(decl, judged)

    def analyze(self, default: TpyExpr, slot: TpyType | None, *, noun: str,
                name: str, loc: object, scope_record: str | None,
                call_refusal: SemanticError) -> JudgedDefault:
        """Analyze resolved default `default` as its filled copy, every leaf
        the referent it names where written (`filled_default`), at `slot`
        (None: a generic slot, the value alone) in a constant context of its
        own, and fold it. A default that folds to a constant, or reads one,
        is that constant; any other is a fresh value per use -- a
        `default_factory` call of a class, or a parameter's value-type
        construction of constants, evaluated at each call omitting it as
        its explicit twin is -- or refused. A
        parameter's default meets `_not_per_call_shape` as written, before
        its analysis, and again over the analyzed copy (`pairs`).
        `call_refusal` is the default's refusal of a call to an
        Iterator-declared user function, raised as soon as one resolves
        (`SemanticContext.refuse_constant_call`)."""
        ctx = self.ctx
        stmts = self.analyzer.stmts
        decl = default.default_decl
        if decl is not None and decl.factory and _calls_function(default):
            # A `default_factory` names a class; a function's call is no
            # constant.
            raise SemanticError(non_constant_default_message(noun),
                                _loc_of(default, loc))
        judged_shape = noun != "field" and not (decl is not None
                                                and decl.factory)
        if judged_shape:
            refusal = self._not_per_call_shape(default, slot, None, None,
                                               IdentitySet(), IdentitySet())
            if refusal is not None:
                raise SemanticError(refusal, _loc_of(default, loc))
        saved_func, saved_probe = ctx.func, ctx.probe_slot
        # A judgment pulled while a call's arguments are probed is published
        # and kept: it is not part of that probe.
        ctx.probe_slot = ProbeSlot.COMMITTED
        self.analyzer._enter_constant_context()
        ctx.func.default_call_refusal = call_refusal
        pairs: IdentityMap[TpyExpr, TpyExpr] = IdentityMap()
        try:
            # A leaf keeps its spelling where the module scope binds it to
            # the referent the default names, so a diagnostic names it as
            # written; any other leaf is a stamped read.
            filled = self.fill(default, default.loc, ctx, pairs=pairs)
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
            # Decided here: a leaf the filled copy spells by its module
            # name reads that referent only in this context, not where an
            # enclosing scope binds the name (a parameter `K`).
            folded, unfolded = self._fold_verdicts(default, pairs)
        finally:
            ctx.func, ctx.probe_slot = saved_func, saved_probe
        if decl is not None and decl.factory:
            return JudgedDefault(init_type, fresh=True)
        if judged_shape:
            refusal = self._not_per_call_shape(default, slot, pairs,
                                               init_type, folded, unfolded)
            if refusal is not None:
                raise SemanticError(refusal, _loc_of(filled, loc))
        if unfolded:
            raise SemanticError(non_constant_default_message(noun),
                                _loc_of(filled, loc))
        if value is NO_VALUE and ref is None:
            # A field's is refused where its class is known
            # (`TypeRegistrar._resolve_slot_default`).
            return JudgedDefault(
                init_type, fresh=True,
                spelled=(default.loc.span_text(ctx.source_lines)
                         if default.loc is not None else None))
        ref_class = ref_type = None
        if ref is not None:
            ref_type = ctx.get_expr_type(ref)
            if ref is not peel_coerce(filled):
                ref_class = ctx.get_expr_type(peel_coerce(filled))
        return JudgedDefault(init_type, value, ref, ref_type, ref_class)

    def _not_per_call_shape(self, written: TpyExpr, slot: 'TpyType | None',
                            pairs: 'IdentityMap[TpyExpr, TpyExpr] | None',
                            own: 'TpyType | None',
                            folded: 'IdentitySet[TpyExpr]',
                            unfolded: 'IdentitySet[TpyExpr]') -> str | None:
        """The refusal of parameter default `written`, judged as written
        (`resolve_default`'s stamps), or None when it is one the language
        admits: a constant, or a value-type class constructor (or a tuple
        of such) whose every argument, recursively, is a constant, such a
        constructor or a tuple of those. A constant is a literal, a `Final`
        name or class constant, an enum member, a builtin conversion of a
        constant (`int64(K)`, `str(4)`), or an operator or attribute over
        constants that folds to one as `constant_value` folds (`2 + 3`,
        `-K`; not `K * 2`, which a `Final` computes). Anything else -- a
        function or static-method call, an operator over values, a read of
        a variable, ClassVar or attribute that is not `Final`, a list, dict
        or set display -- may run code, read state the call cannot see or
        build a reference type. The ONE rule a parameter default meets:
        re-admitting calls is a change here.

        Before the default's analysis (`pairs` None) only what its spelling
        shows is judged; after it, `pairs` maps each written node to its
        analyzed copy (`filled_default`) and `own` its analyzed type, and
        the rule's typed side conditions are judged too: an operator or
        attribute folds (`folded`, `_fold_verdicts`); a default computed at each call (one that does
        not fold) has a slot and a type of its own that are value types
        holding no borrow, and so is each class it constructs
        (`_holds_no_borrow`)."""
        ctx = self.ctx

        def analyzed(w: TpyExpr) -> TpyExpr | None:
            if pairs is None:
                return None
            node = pairs.get(w)
            assert node is not None, f"default part {w!r} not analyzed"
            return _analyzed_part(node)

        def folds(w: TpyExpr) -> bool:
            return pairs is None or w in folded

        def per_use(t: 'TpyType') -> str | None:
            if self._value_type(t) and _holds_no_borrow(t):
                return None
            return _per_use_refusal("parameter", t, self)

        def shape(why: str) -> str:
            return per_call_refusal(why)

        def class_variable(spelled: str, name: str) -> str:
            return (f"Default parameter value reads '{spelled}', a class "
                    f"variable; declare it '{name}: Final = ...' to make it "
                    f"a constant, or pass the value at each call")

        per_call_value = pairs is not None and not folds(written)

        def judge(w: TpyExpr) -> tuple[str | None, bool]:
            """(refusal, whether `w` constructs a value at each call)."""
            if isinstance(w, (TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
                              TpyStrLiteral, TpyBytesLiteral,
                              TpyNoneLiteral)):
                return None, False
            if isinstance(w, TpyName):
                ref = w.default_referent
                if ref is not None and ref.final:
                    return None, False
                if ref is not None and ref.class_owner is not None:
                    owner = ref.class_owner.name.rsplit('.', 1)[-1]
                    return class_variable(f"{owner}.{w.name}", w.name), False
                return shape(f"reads '{w.name}', which is not Final"), False
            if isinstance(w, TpyFieldAccess):
                return judge_attribute(w)
            if isinstance(w, (TpyCall, TpyMethodCall)):
                return judge_call(w)
            if isinstance(w, TpyTupleLiteral):
                built = False
                for e in w.elements:
                    why, per_call = judge(e)
                    if why is not None:
                        return why, False
                    built = built or per_call
                return None, built
            # After the analysis only: a display's reference type, which
            # the analyzed type's own refusal names, is refused first.
            if isinstance(w, _DISPLAYS) and pairs is not None:
                return shape(f"builds a {_DISPLAY_NAMES[type(w)]}"), False
            for part in _parts(w):
                why, per_call = judge(part)
                if why is not None:
                    return why, False
                if per_call:
                    return shape(_operator_why(w)), False
            if pairs is not None and not folds(w):
                # The hint names a Final of the expression as written,
                # which may spell a leaf the filled copy shortens.
                node = analyzed(w)
                if (not isinstance(w, TpyBinOp)
                        or self.analyzer.stmts.find_nonconstant_leaf(
                            w, ctx.get_expr_type(node)) is not None):
                    return non_constant_default_message("parameter"), False
                return _unfolded_why(w), False
            return None, False

        def judge_attribute(w: TpyFieldAccess) -> tuple[str | None, bool]:
            path = name_path(w)
            spelled = ".".join(path) if path is not None else w.field
            if w.enum_member_of is not None:
                return None, False
            if (w.class_constant_owner is not None
                    or w.module_var_access is not None):
                if w.default_reads_final:
                    return None, False
                if w.class_constant_owner is not None:
                    return class_variable(spelled, w.field), False
                return shape(f"reads '{spelled}', which is not Final"), False
            # An attribute of a value (`Leaf(9).v`, `E.A.value`, `p.K`).
            why, per_call = judge(w.obj)
            if why is not None:
                return why, False
            receiver = name_path(w.obj)
            if per_call or receiver is None:
                return shape(f"reads attribute '{w.field}' of a value that "
                             f"is not a constant"), False
            if pairs is not None and not folds(w):
                return shape(f"reads attribute '{w.field}' of "
                             f"'{'.'.join(receiver)}', which is not a "
                             f"constant"), False
            return None, False

        def judge_call(w: 'TpyCall | TpyMethodCall') -> tuple[str | None,
                                                               bool]:
            callee = w.func if isinstance(w, TpyCall) else w
            ref = getattr(callee, "default_referent", None)
            if (pairs is None and ref is not None
                    and ref.callee is DefaultCallee.UNBOUND):
                # The call's own analysis names what is missing.
                return None, False
            record = None
            if ref is not None and ref.callee is DefaultCallee.CLASS:
                assert ref.ctor is not None
                record = (ref.ctor.record_info
                          if ref.ctor.record_info is not None
                          else ctx.class_of_binding(ref.ctor))
            spelled = _callee_spelling(w)
            if record is None:
                return shape(f"calls '{spelled}'"), False
            # A builtin conversion runs the argument's own dunder
            # (`str(Dur(1))` its `__str__`, `str((1, 2))` the tuple's):
            # only a scalar constant's is admitted.
            conversion = record.builtin_type_key is not None
            for arg in (*w.args, *w.kwargs.values()):
                why, per_call = judge(arg)
                if why is not None:
                    return why, False
                if conversion and (per_call
                                   or isinstance(arg, TpyTupleLiteral)):
                    return shape(f"calls '{spelled}' on a value that is "
                                 f"not a constant"), False
            node = analyzed(w)
            built = ctx.get_expr_type(node) if node is not None else None
            if built is not None:
                refused = per_use(built)
                if refused is not None:
                    return refused, False
            if w in unfolded:
                return non_constant_default_message("parameter"), False
            # A conversion of constants that folds (`int64(K)`) is an
            # operand an operator may fold; one that does not (`str(4)`)
            # is computed at each call.
            return None, not conversion or (pairs is not None
                                            and not folds(w))

        if per_call_value:
            for t in (slot, own):
                if t is not None:
                    refused = per_use(t)
                    if refused is not None:
                        return refused
        return judge(written)[0]

    def _fold_verdicts(
            self, written: TpyExpr, pairs: 'IdentityMap[TpyExpr, TpyExpr]'
    ) -> 'tuple[IdentitySet[TpyExpr], IdentitySet[TpyExpr]]':
        """The parts of default `written`, analyzed as `pairs` maps them,
        that fold to a constant (`constant_value`), and those that are a
        number conversion (`_converts_number`) that does not: one of
        constants folds unless the value does not fit, where its twin
        raises, so it is refused, never computed at each call. Asked
        inside the default's own constant context."""
        ctx = self.ctx
        folded: IdentitySet[TpyExpr] = IdentitySet()
        unfolded: IdentitySet[TpyExpr] = IdentitySet()

        def visit(w: TpyExpr) -> bool:
            node = pairs.get(w)
            if node is None:
                return True
            value, ref = constant_value(_analyzed_part(node),
                                        ctx.get_expr_type,
                                        ctx.constant_ref_value)
            if ref is not None or value is not NO_VALUE:
                folded.add(w)
            elif _converts_number(node):
                unfolded.add(w)
            return True

        walk_expr_tree(written, visit)
        return folded, unfolded

    def _value_type(self, t: 'TpyType') -> bool:
        return self.analyzer.protocols.type_conforms_to_protocol(
            unwrap_qualifiers(t), VALUE_TYPE_PROTOCOL)

    # -- each slot a default fills, analyzed as the same value written there

    def land_param(self, default: TpyExpr, slot: TpyType, *, noun: str,
                   name: str, callee: 'FunctionInfo', index: int) -> None:
        """Analyze default `default` at parameter `index` of `callee`, of
        type `slot`, as the same value passed as an explicit argument
        there, and keep the analyzed argument with the slot
        (`DefaultLandings`, keyed by the callee's body)."""
        roots: list[TpyExpr] = []
        with self._slot_analysis(roots):
            pairs: IdentityMap = IdentityMap()
            node = self._materialized(default, pairs)
            roots.append(node)
            init = self._as_argument(node, slot, f"{noun} '{name}'")
            self._refuse_unheld_constant(
                default, init, default_boundary(node), f"{noun} '{name}'",
                non_constant_default_message(noun))
            built = self._factory_spelled(default, node, name)
        self._store(SlotKind.PARAM, param_owner(callee), index,
                    DefaultLanding(SlotKind.PARAM, slot, init, node,
                                   self.ctx.module_name, default,
                                   callee=callee, index=index,
                                   factory_class=built, pairs=pairs))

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
        info = (self.ctx.registry.get_record(record.name)
                if record is not None else None)
        roots: list[TpyExpr] = []
        with self._slot_analysis(roots):
            pairs: IdentityMap = IdentityMap()
            node = self._materialized(default, pairs)
            roots.append(node)
            init = self._as_argument(node, slot, "default")
            built = self._factory_spelled(
                default, node, field_name if record is not None
                else callee.params[index].name if callee is not None
                else "")
            # The value converts per instantiation: its record is the
            # declared slot as written, naming the type parameter; each call
            # filling it converts its own copy.
            if record is not None:
                fld = next((f for f in info.fields if f.name == field_name),
                           None) if info is not None else None
                declared = fld.type if fld is not None else None
            else:
                declared = (callee.params[index].type
                            if callee is not None else None)
            if declared is not None and contains_type_param(declared):
                record_value(self.ctx, default_boundary(node), node, declared,
                             row="A-def-T", kind=Kind.CHECK, stands=True)
        landing = DefaultLanding(
            SlotKind.PARAM, slot, init, node, self.ctx.module_name, default,
            callee=callee, index=index,
            record=record.name if record is not None else None,
            init_owned=(record is not None
                        and self._init_owned(default, record)),
            factory_class=built, pairs=pairs)
        if record is not None:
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
        judged = judged_of(default)
        if (judged is not None and judged.type is not None
                and judged.ref is None and isinstance(judged.value, str)
                and is_char_literal_init(unwrap_qualifiers(slot),
                                         judged.type,
                                         TpyStrLiteral(judged.value))):
            roots: list[TpyExpr] = []
            with self._slot_analysis(roots):
                pairs: IdentityMap = IdentityMap()
                node = self._materialized(default, pairs)
                roots.append(node)
                self.analyzer.stmts.expr.analyze_at_slot(
                    node, slot, CoercionContext.ASSIGN)
            self._store(SlotKind.FIELD, info, name, DefaultLanding(
                SlotKind.FIELD, slot, node, node, ctx.module_name, default,
                record=record.name, pairs=pairs))
            return
        loc = default.loc
        carrier = self.analyzer.registrar.synthetic_def(
            "__init__", [], module=ctx.module_name, is_method=True, loc=loc,
            spelled=f"{record.name}.{name}")
        # The class's own `__init__`, for the write rules: a frozen
        # dataclass, a value type, a readonly field take a write there.
        with self._slot_analysis(), ctx.record_scope(record):
            ctx.func.current_function = carrier
            ctx.func.body_root = carrier
            scope = Scope(parent=ctx.global_scope)
            ns = Namespace(parent=ctx.type_param_levels(ctx.global_ns, record))
            ctx.func.current_scope = scope
            ctx.func.current_ns = ns
            self.analyzer.bind_receiver(carrier, record, scope, ns)
            # Materialized in the carrier's scope: a module variable its
            # `self` shadows is a stamped read.
            pairs: IdentityMap = IdentityMap()
            node = self._materialized(default, pairs)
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
            built = self._factory_spelled(default, node, name)
        self._store(SlotKind.FIELD, info, name, DefaultLanding(
            SlotKind.FIELD, slot, analyzed, node, ctx.module_name, default,
            record=record.name,
            init_owned=self._init_owned(default, record),
            factory_class=built, pairs=pairs))

    @staticmethod
    def _init_owned(default: TpyExpr, record: TpyRecord) -> bool:
        """Whether a user-written `__init__` of `record` owns field default
        `default`'s factory: CPython's dataclass runs a `default_factory`
        only in the `__init__` it synthesizes."""
        decl = default.default_decl
        init = record.init_method
        return (decl is not None and decl.factory
                and init is not None and not init.is_macro_generated)

    def land_glue(self, default: TpyExpr, local: TpyType, *,
                  name: str, owner: object, index: int) -> None:
        """Analyze default `default` of an `@export` parameter `name` --
        parameter `index` of the exported declaration `owner` (its body, or
        a bodiless constructor's class) -- as the value of the glue's owned
        boundary local of type `local`, and keep the analyzed declaration
        with the glue slot."""
        roots: list[TpyExpr] = []
        with self._slot_analysis(roots):
            pairs: IdentityMap = IdentityMap()
            node = self._materialized(default, pairs)
            roots.append(node)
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
            SlotKind.GLUE, local, decl, node, self.ctx.module_name, default, pairs=pairs))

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
        if judged is None or judged.type is None:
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

    def _materialized(self, default: TpyExpr,
                      pairs: 'IdentityMap | None' = None) -> TpyExpr:
        """The default's node for a declaration's slot, at its own loc
        (`materialized_default`), read in the scope being analyzed; `pairs`
        receives each written node of a copied default with its copy."""
        return self.materialize(default, default.loc, self.ctx, pairs=pairs,
                                folds=self._folds)

    def _store(self, role: SlotKind, owner: object, key: object,
               landing: DefaultLanding) -> None:
        if landing.default in self._folds:
            landing = dc_replace(landing, folded=True)
        self.ctx.default_landings.put(role, owner, key, landing)

    def _factory_spelled(self, written: TpyExpr, node: TpyExpr,
                         name: str) -> 'TpyType | None':
        """`DefaultLanding.factory_class`: the class a `default_factory`
        written as a bare class (`K`, a call with no argument) constructs,
        when the construction fills a default computed at each call and
        the class's generated zero-argument constructor computes it
        (`delegating_default_ctor`). A class with no such constructor (one
        inheriting its initializer) is refused: the field's initializer
        would have to spell the filled call where the class is declared,
        which a constant default never needs. Inside
        the slot's analysis: a factory spelled `K()` renders nothing of
        the analyzed construction, so its landings are not published."""
        decl = written.default_decl
        if (decl is None or not decl.factory or not isinstance(written, TpyCall)
                or written.args or written.kwargs):
            return None
        call = peel_coerce(node)
        fi = (call.resolved_function_info if isinstance(call, TpyCall)
              else None)
        if fi is None:
            return None
        per_call = any(
            p.default_expr is not None and per_call_default(p.default_expr)
            for p in fi.params)
        if not (fi.initializes_type and per_call):
            return None
        built = self.ctx.get_expr_type(call)
        info = (self.ctx.registry.get_record_for_type(built)
                if built is not None else None)
        if not delegating_default_ctor(info):
            raise SemanticError(
                f"Field '{name}' has default_factory '{built}', whose "
                f"initializer takes a default computed at each call; use a "
                f"constant default or compute it in '__init__'",
                written.loc)
        self.ctx.func.union_landings = IdentityMap()
        return built

    @contextmanager
    def _slot_analysis(self, read_roots: 'list[TpyExpr] | None' = None, *,
                       query: bool = False) -> Iterator[None]:
        """A default's analysis at one slot: in a function state of its own
        (`default_check_scope`), in a constant context reading the module's
        bindings; the settle records the reads of `read_roots` (the analyzed
        value), which no function body holds."""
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
                    self.analyzer.deduction.resolve_all(read_roots or ())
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
        """A default that folds to a constant value or reads a constant:
        where its twin converts the value with a check at run time (a
        constant narrowed into a fixed-width slot), the check is the
        default's own, made here on its folded value against the member the
        conversion lands in -- the union member the analysis landed at
        `boundary`, an optional's payload (`int_payload`), as the render
        reads them -- and refused with `unheld` for a constant read the
        member does not hold (`_refuse_value`). A default with no folded
        value and no constant read (a parameter default computed at each
        call, a factory's call) has no value to check: its twin's check at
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


def per_call_refusal(why: str) -> str:
    """The refusal of a parameter default that `why`."""
    return (f"Default parameter value {why}; a default may only use "
            f"constants, Final names and value-type constructors of them; "
            f"pass the value at each call")


def _operator_why(expr: TpyExpr) -> str:
    """How the refusal of a parameter default names an operator over a
    value that is not a constant (`DefaultJudge._not_per_call_shape`)."""
    if isinstance(expr, TpyBinOp):
        op = {"&&": "and", "||": "or", "div": "/"}.get(expr.op, expr.op)
        return f"applies '{op}' to a value that is not a constant"
    return "computes a value that is not a constant"


def _calls_function(expr: TpyExpr) -> bool:
    """Whether default call `expr`'s callee names a function where it is
    written (`DefaultCallee.FUNCTION`)."""
    callee = expr.func if isinstance(expr, TpyCall) else None
    ref = callee.default_referent if isinstance(callee, TpyName) else None
    return ref is not None and ref.callee is DefaultCallee.FUNCTION


def _analyzed_part(node: TpyExpr) -> TpyExpr:
    """Analyzed default part `node` as its value: past coercions and the
    expansion of a call the compiler expands (`Outer.In(3)` is analyzed as
    the construction it expands to)."""
    node = peel_coerce(node)
    while (isinstance(node, (TpyCall, TpyMethodCall))
           and node.macro_expansion is not None):
        node = peel_coerce(node.macro_expansion)
    return node


def _converts_number(expr: TpyExpr) -> bool:
    """Whether analyzed default `expr` is a number conversion
    (`numeric_ctor_of`), negated or not."""
    expr = peel_coerce(expr)
    while isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+"):
        expr = peel_coerce(expr.operand)
    return numeric_ctor_of(expr) is not None


def _unfolded_why(expr: TpyExpr) -> str:
    """The refusal of a parameter default applying a binary operator to
    constants that does not fold to a constant (`constant_value`) but that
    a `Final` initializer computes (`find_nonconstant_leaf`)."""
    assert isinstance(expr, TpyBinOp), expr
    shown = {"&&": "and", "||": "or", "div": "/"}.get(expr.op, expr.op)
    return (f"Default parameter value applies '{shown}' to constants, which "
            f"a default does not compute; declare the value as a Final and "
            f"use its name")


def _parts(expr: TpyExpr) -> list[TpyExpr]:
    """The operands of an operator or composite default `expr`
    (`default_parts_copy`'s table); none for a leaf."""
    if isinstance(expr, TpyUnaryOp):
        return [expr.operand]
    if isinstance(expr, TpyBinOp):
        return [expr.left, expr.right]
    parts: list[TpyExpr] = []

    def collect(e: TpyExpr) -> TpyExpr:
        parts.append(e)
        return e

    default_parts_copy(expr, collect)
    return parts


def _callee_spelling(call: 'TpyCall | TpyMethodCall') -> str:
    """The callee of a default's call as written (`Host.make`, `make`)."""
    if isinstance(call, TpyCall):
        path = name_path(call.func)
        return ".".join(path) if path else call.func_name
    path = name_path(call.obj)
    return ".".join((*path, call.method)) if path else call.method


def _holds_no_borrow(t: 'TpyType') -> bool:
    """Whether a value of type `t` is proved to hold no borrow: the allow
    list a per-use default's type passes."""
    # An unlanded number literal is a number, which holds none.
    bare = resolve_int_literals(unwrap_qualifiers(t), INT64)
    return loan_class(bare).holds is Loan.NO


def _per_use_refusal(noun: str, refused: 'TpyType',
                     judge: 'DefaultJudge') -> str:
    """The refusal of a default that is no constant at a type no per-use
    value has (`DefaultJudge._not_per_call_shape`): a reference type, or
    a value type holding a borrow."""
    # A literal's type, not decided yet, as the type it spells.
    shown = user_type_name(refused, judge.ctx.default_int_for_literal)
    why = (f"'{shown}' holds a view, a pointer or a callable"
           if judge._value_type(refused)
           else f"'{shown}' is a reference type")
    return (f"{non_constant_default_message(noun)}; {why} (use None, or "
            f"field(default_factory=...) for a field)")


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
