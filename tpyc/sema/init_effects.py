"""Whether a value's construction runs user code with effects: the
constructor question asks it of the `__init__` a construction `Rec(...)`
runs, `init_has_effects` of every `__init__` a storage type's
value-initialization (`T x{};`) runs, over the shared storage walk
(`typesys.stored_parts`). The placeholder warning and the resumable-frame
layout key on the one answer. Anything not proven free of user code
counts as effects."""

from __future__ import annotations

from enum import Enum, auto
from collections.abc import Callable
from typing import Any

from ..compilation_context import compiled_module, get_current_compiler
from ..parse.nodes import (DefaultCallee, TpyAssign, TpyBoolLiteral,
                           TpyBytesLiteral, TpyCall, TpyCoerce, TpyExprStmt,
                           TpyFieldAccess, TpyFloatLiteral, TpyIntLiteral,
                           TpyName, TpyNoneLiteral, TpyPassStmt,
                           TpyStrLiteral, TpyUnaryOp, blocks_opened)
from ..type_def_registry import is_enum_type, type_def_of
from ..typesys import (CycleWalk, FieldInfo, FloatLiteralType,
                       IntLiteralType, NominalType, NoneType, OptionalType,
                       RecordInfo, Step, StepKind, TpyType, TupleType,
                       TypeParamRef, init_is_default_ctor, judged_of,
                       labeled_fields_and_parents_under_args,
                       record_type_arg_subst, stored_parts,
                       substitute_type_params_structural,
                       union_or_wrapper_alternatives, unwrap_storage,
                       written_default)


class InitEffects(Enum):
    """Whether value-initializing a storage type runs user code with
    effects: YES, NO, or MAYBE where an open type parameter or extent
    decides."""
    NO = auto()
    YES = auto()
    MAYBE = auto()

    def join(self, other: 'InitEffects') -> 'InitEffects':
        if InitEffects.YES in (self, other):
            return InitEffects.YES
        if InitEffects.MAYBE in (self, other):
            return InitEffects.MAYBE
        return InitEffects.NO


_Answer = tuple[InitEffects, RecordInfo | None]
_NONE: _Answer = (InitEffects.NO, None)


def init_has_effects(typ: TpyType) -> _Answer:
    """Whether value-initializing `typ`'s storage (`T x{};`) runs an
    `__init__` with effects, and the first effectful record the walk
    reaches. A union builds its first alternative, an Optional nothing, an
    `Array[T, 0]` nothing; an open type parameter or extent is MAYBE."""
    return _Walk().step(stored_parts(typ))


def _join(a: _Answer, b: _Answer) -> _Answer:
    if a[0] is InitEffects.YES:
        return a
    if b[0] is InitEffects.YES:
        return b
    if InitEffects.MAYBE in (a[0], b[0]):
        return InitEffects.MAYBE, None
    return _NONE


class _Walk:
    """One question's walk: a record reached again while its own answer is
    in progress is taken as inert there (it adds no code of its own), and
    only answers that assumption did not decide are memoized."""

    def __init__(self) -> None:
        self.cycles = CycleWalk()
        compiler = get_current_compiler()
        self.memo = compiler.init_inert_facts if compiler is not None else None

    def step(self, step: Step) -> _Answer:
        k = step.kind
        if k is StepKind.OPEN:
            return InitEffects.MAYBE, None
        if k is StepKind.UNION:
            return self.step(stored_parts(step.parts[0][1]))
        if k is StepKind.ARRAY and step.extent == 0:
            return _NONE
        if k in (StepKind.TUPLE, StepKind.ARRAY):
            result = _NONE
            for _clause, part in step.parts:
                result = _join(result, self.step(stored_parts(part)))
                if result[0] is InitEffects.YES:
                    break
            if (k is StepKind.ARRAY and step.extent is None
                    and result[0] is InitEffects.YES):
                # Zero elements build nothing: the extent decides.
                return InitEffects.MAYBE, None
            return result
        if k is not StepKind.RECORD:
            return _NONE
        return self.value_init(step.record, tuple(step.type_args))

    def value_init(self, rec: RecordInfo, args: tuple) -> _Answer:
        """`Rec x{};`: the record's zero-argument `__init__`, or its
        defaulted constructor building every field and base."""
        if init_is_default_ctor(rec):
            e = self.ctor(rec, args)
            return (e, rec if e is InitEffects.YES else None)
        return self._memoized(("value", args), rec,
                              lambda: self._parts(rec, args, set(),
                                                  default_built=True,
                                                  value_init=True))

    def ctor(self, rec: RecordInfo, args: tuple,
             supplied: int = 0) -> InitEffects:
        """Whether the `__init__` a construction `Rec(...)` runs at type
        args `args`, given `supplied` positional arguments (whose
        parameters' defaults do not run), does anything beyond storing,
        whatever its arguments are:
        every parameter default and every value it stores into a declared
        data field is a parameter, a read, a constant or an inert
        construction, every field it does not store has an inert in-class
        initializer or default-builds inertly, and every base is inert. A
        native constructor is inert by the binding's contract."""
        if rec.is_native or rec.builtin_type_key:
            return InitEffects.NO
        return self._memoized(("ctor", args, supplied), rec,
                              lambda: (self._ctor(rec, args, supplied),
                                       None))[0]

    def _memoized(self, kind: tuple, rec: RecordInfo,
                  compute: Callable[[], _Answer]) -> _Answer:
        per_rec = self.memo.get(rec) if self.memo is not None else None
        if per_rec is not None and kind in per_rec:
            return per_rec[kind]

        def store(answer: _Answer) -> None:
            if self.memo is not None:
                self.memo.setdefault(rec, {})[kind] = answer

        return self.cycles.visit((id(rec), kind), compute, _NONE, store,
                                 lambda a: a[0] is InitEffects.YES)

    def _ctor(self, rec: RecordInfo, args: tuple,
              supplied: int) -> InitEffects:
        stored: set[str] = set()
        subst = record_type_arg_subst(rec, args) if args else {}
        effects = InitEffects.NO
        if rec.defines_own_init:
            inits = rec.methods.get("__init__") or []
            fn = inits[0].body if inits else None
            if fn is None:
                return InitEffects.YES
            for _n, _pt, d in rec.init_params[supplied:]:
                if d is not None:
                    effects = effects.join(self._default(d))
            fields = {f.name for f in rec.fields}
            for stmt in blocks_opened(fn.body):
                if isinstance(stmt, TpyPassStmt):
                    continue
                if (isinstance(stmt, TpyExprStmt)
                        and isinstance(stmt.expr, TpyStrLiteral)):
                    continue
                if not isinstance(stmt, TpyAssign):
                    return InitEffects.YES
                tgt = stmt.target
                if not (isinstance(tgt, TpyFieldAccess)
                        and isinstance(tgt.obj, TpyName)
                        and tgt.obj.name == "self"
                        and tgt.field in fields
                        and tgt.field not in rec.properties
                        and tgt.resolved_property is None):
                    return InitEffects.YES
                effects = effects.join(
                    self._body_value(stmt.value, rec, subst))
                stored.add(tgt.field)
                if effects is InitEffects.YES:
                    return effects
        # A constructor the compiler synthesizes stores every field it is
        # given: only an in-class initializer runs code there.
        synthesized = not rec.has_init
        return effects.join(self._parts(rec, args, stored,
                                        default_built=not synthesized)[0])

    def _parts(self, rec: RecordInfo, args: tuple, stored: set[str], *,
               default_built: bool, value_init: bool = False) -> _Answer:
        """The fields a constructor leaves to their in-class initializer or
        to default construction (`default_built`), and the bases; under
        `value_init`, the defaulted `Rec()`, which default-builds its bases
        rather than running an inherited `__init__`."""
        result = _NONE
        own_init = rec.defines_own_init or value_init
        for fld, t in labeled_fields_and_parents_under_args(rec, args):
            if fld is None:
                if isinstance(t, NominalType) and t.is_protocol:
                    continue
                part = self._base(t, inherited=not own_init)
            elif fld.name in stored:
                continue
            elif fld.default_expr is not None:
                e = self._field_default(fld)
                part = (e, rec if e is InitEffects.YES else None)
            elif default_built:
                part = self.step(stored_parts(t))
            else:
                continue
            result = _join(result, part)
            if result[0] is InitEffects.YES:
                return result
        return result

    def _base(self, t: TpyType, *, inherited: bool) -> _Answer:
        """A base: built by the `__init__` the class inherits from it, or
        default-built when the class's own `__init__` does not call it."""
        base = _record_of(t)
        if base is None:
            return _NONE
        base_args = tuple(t.type_args) if isinstance(t, NominalType) else ()
        if inherited and base.has_init:
            e = self.ctor(base, base_args)
            return (e, base if e is InitEffects.YES else None)
        return self.step(stored_parts(t))

    def _field_default(self, fld: FieldInfo) -> InitEffects:
        """An in-class initializer (a `default_factory` is its call)."""
        return self._default(fld.default_expr)

    def _default(self, expr: Any) -> InitEffects:
        """A written default, as sema judged it: a folded constant or a
        constant's read runs nothing; otherwise it must be an inert
        construction, its callee read off the referent sema bound where the
        default is written."""
        judged = judged_of(expr)
        if judged is not None and (judged.has_value
                                   or judged.ref is not None):
            return InitEffects.NO
        return self._written(written_default(expr),
                             judged.type if judged is not None else None)

    def _written(self, expr: Any, typ: TpyType | None) -> InitEffects:
        while isinstance(expr, TpyCoerce):
            expr = expr.expr
        if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
                             TpyBytesLiteral, TpyBoolLiteral,
                             TpyNoneLiteral, TpyName)):
            return InitEffects.NO
        if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+"):
            # A sign over a literal; over anything else its dunder decides.
            inner = expr.operand
            return (InitEffects.NO
                    if isinstance(inner, (TpyIntLiteral, TpyFloatLiteral))
                    else InitEffects.YES)
        if not isinstance(expr, TpyCall) or expr.kwargs:
            return InitEffects.YES
        referent = getattr(expr.func, "default_referent", None)
        binding = referent.ctor if referent is not None else None
        built = binding.record_info if binding is not None else None
        if (referent is None or referent.callee is not DefaultCallee.CLASS
                or built is None):
            return InitEffects.YES
        if built.is_native or built.builtin_type_key:
            # A conversion: user code runs unless every argument is a
            # literal of a builtin type.
            ok = all(isinstance(_unsigned(a), (
                TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
                TpyBytesLiteral, TpyBoolLiteral, TpyNoneLiteral))
                for a in expr.args)
            return InitEffects.NO if ok else InitEffects.YES
        effects = InitEffects.NO
        for a in expr.args:
            effects = effects.join(self._written(a, None))
        if (isinstance(typ, NominalType) and _record_of(typ) is built):
            args = tuple(typ.type_args)
        elif built.type_params:
            return InitEffects.YES
        else:
            args = ()
        return effects.join(self.ctor(built, args, len(expr.args)))

    def _body_value(self, expr: Any, rec: RecordInfo, subst: dict) -> InitEffects:
        """A value an `__init__` body stores: a parameter or other read, a
        literal, a sign over a builtin operand, a builtin conversion of
        builtin operands, or an inert construction over such values."""
        while isinstance(expr, TpyCoerce):
            expr = expr.expr
        if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
                             TpyBytesLiteral, TpyBoolLiteral, TpyNoneLiteral,
                             TpyName)):
            return InitEffects.NO
        if isinstance(expr, TpyFieldAccess):
            if expr.resolved_property is not None or expr.property_setter:
                return InitEffects.YES
            return self._body_value(expr.obj, rec, subst)
        if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+"):
            return (self._body_value(expr.operand, rec, subst)
                    .join(_operand(_expr_type(rec, expr.operand), subst)))
        if not isinstance(expr, TpyCall) or expr.kwargs:
            return InitEffects.YES
        effects = InitEffects.NO
        for a in expr.args:
            effects = effects.join(self._body_value(a, rec, subst))
        fi = expr.resolved_function_info
        if fi is None:
            return InitEffects.YES
        built: RecordInfo | None = None
        if fi.is_constructor:
            built = _record_of(fi.return_type)
            if built is not None and not (built.is_native
                                          or built.builtin_type_key):
                ret = _subst(fi.return_type, subst)
                return effects.join(self.ctor(built, tuple(ret.type_args),
                                              len(expr.args)))
        elif not (fi.name == "__init__" and fi.owning_type_qname is not None):
            return InitEffects.YES
        # A builtin's construction or stub `__init__` (`int32(x)`,
        # `str(k)`) dispatches to its argument's dunders: inert only over
        # builtin operands.
        for a in expr.args:
            effects = effects.join(_operand(_expr_type(rec, a), subst))
        return effects


def _unsigned(expr: Any) -> Any:
    if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+"):
        return expr.operand
    return expr


def _subst(t: TpyType, subst: dict) -> TpyType:
    return substitute_type_params_structural(t, subst) if subst else t


def _expr_type(rec: RecordInfo, expr: Any) -> TpyType | None:
    """The analyzed type of an expression of `rec`'s `__init__` body."""
    compiled = compiled_module(rec.defining_module or rec.module)
    analyzer = compiled.analyzer if compiled is not None else None
    if analyzer is None:
        return None
    return analyzer.ctx.get_expr_type(expr)


def _operand(t: TpyType | None, subst: dict) -> InitEffects:
    """Whether a builtin operation's dunder on a value of `t` is free of
    user code: a builtin type over builtin type arguments is; a user class,
    an enum or a protocol may run its own; an open parameter decides."""
    if t is None:
        return InitEffects.YES
    t = unwrap_storage(_subst(t, subst))
    if isinstance(t, TypeParamRef):
        return InitEffects.MAYBE
    if isinstance(t, (IntLiteralType, FloatLiteralType, NoneType)):
        return InitEffects.NO
    if isinstance(t, OptionalType):
        return _operand(t.inner, {})
    if isinstance(t, TupleType):
        parts: Any = t.element_types
    else:
        alts = union_or_wrapper_alternatives(t)
        if alts:
            parts = alts
        elif (isinstance(t, NominalType) and not t.is_protocol
              and not is_enum_type(t)):
            rec = _record_of(t)
            if rec is not None and not (rec.is_native
                                        or rec.builtin_type_key):
                return InitEffects.YES
            if rec is None and type_def_of(t) is None:
                return InitEffects.YES
            parts = [a for a in t.type_args if isinstance(a, TpyType)]
        else:
            return InitEffects.YES
    effects = InitEffects.NO
    for p in parts:
        effects = effects.join(_operand(p, {}))
    return effects


def _record_of(t: Any) -> RecordInfo | None:
    if not isinstance(t, NominalType):
        return None
    td = type_def_of(t)
    return td.record if td is not None else None
