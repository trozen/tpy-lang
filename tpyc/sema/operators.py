"""
TurboPython Operator Resolution

Binary and unary operator resolution using the type registry.
"""

from __future__ import annotations
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING, Callable, Iterable, Iterator, NamedTuple

from ..typesys import (
    TpyType, IntLiteralType, FloatLiteralType, LiteralType, ReadonlyType,
    ResolvedBinop, ResolvedUnaryop, FunctionInfo, ParamInfo, RecordInfo,
    FLOAT, PendingContainerType, OwnType, unwrap_ref_type,
    unwrap_readonly, unwrap_qualifiers, OptionalType, resolve_int_literals,
    substitute_type_params_simple, is_any_float_type, answers_as_call,
    PendingViewType, STR, is_any_str_type, record_owner, same_class,
    through_view, readonly_access, repr_shape,
)
from ..parse import TpyAugAssign, TpyBinOp, TpyExpr, TpyUnaryOp
from .overloads import (CallShape, call_ranking,
                        filter_receiver_overloads,
                        OverloadAmbiguityError, converts_literal_to_base,
                        pins_const_receiver)
from .literal_utils import numeric_literal_type
from .receiver_calls import receiver_is_readonly
from ..coercions import (resolve_coercion, context_free_wrap_template,
                         CoercionContext, coercion_refuses_value)
from ..type_def_registry import is_fixed_int_type, is_big_int_type
from tpyc import modules as builtin_modules

if TYPE_CHECKING:
    from .context import Operand, SemanticContext
    from .protocols import ProtocolChecker as ProtocolCheckerObj
    from .type_ops import TypeOperations
    from .compatibility import TypeCompatibility
    ProtocolChecker = Callable[[TpyType, TpyType], bool]

from .bound_check import (bound_violation_text, builtin_owned,
                          find_method_class_param_bound_violation)


# C++ templates for user-defined dunder methods (used for unified operator resolution)
# These use C++ operator syntax which works for user types with operator overloads
DUNDER_CPP_TEMPLATES: dict[str, str] = {
    # Binary operators
    "__add__": "({self}) + ({0})",
    "__sub__": "({self}) - ({0})",
    "__mul__": "({self}) * ({0})",
    "__truediv__": "({self}) / ({0})",
    # C++ has no `//`; lower to a direct method call so `//` stays distinct
    # from `/` (a type may define both __truediv__ and __floordiv__ with the
    # same operand type -- e.g. timedelta -- which cannot share operator/).
    "__floordiv__": "({self}).__floordiv__({0})",
    "__mod__": "({self}) % ({0})",
    "__pow__": "std::pow({self}, {0})",
    "__lshift__": "({self}) << ({0})",
    "__rshift__": "({self}) >> ({0})",
    "__and__": "({self}) & ({0})",
    "__or__": "({self}) | ({0})",
    "__xor__": "({self}) ^ ({0})",
    # Comparison operators
    "__eq__": "({self}) == ({0})",
    "__ne__": "({self}) != ({0})",
    "__lt__": "({self}) < ({0})",
    "__le__": "({self}) <= ({0})",
    "__gt__": "({self}) > ({0})",
    "__ge__": "({self}) >= ({0})",
    # Reverse operators
    "__radd__": "({0}) + ({self})",
    "__rsub__": "({0}) - ({self})",
    "__rmul__": "({0}) * ({self})",
    "__rtruediv__": "({0}) / ({self})",
    "__rfloordiv__": "({self}).__rfloordiv__({0})",
    "__rmod__": "({0}) % ({self})",
    "__rpow__": "std::pow({0}, {self})",
    "__rlshift__": "({0}) << ({self})",
    "__rrshift__": "({0}) >> ({self})",
    "__rand__": "({0}) & ({self})",
    "__ror__": "({0}) | ({self})",
    "__rxor__": "({0}) ^ ({self})",
    # Unary operators
    "__pos__": "+({self})",
    "__neg__": "-({self})",
    "__invert__": "~({self})",
    # Conversion methods (used for operator promotion)
    "__int__": "({self}).__int__()",
}


# Every dunder the resolver below dispatches an operator to. Not the
# codegen friend-shim tables: a use renders the dunder without its template
# argument whether it goes through a friend operator (`+`, `==`, `+` with
# the record on the right) or a direct call (`+=`, `//`, unary `-`), and
# `param_val_or_cref_t<C>` cannot be deduced at either, so a user method among
# all of these with a type parameter of its own fails the C++ build.
OPERATOR_DUNDERS: frozenset[str] = frozenset(
    list(builtin_modules.BINOP_TO_METHOD.values())
    + list(builtin_modules.BINOP_TO_RMETHOD.values())
    + list(builtin_modules.AUGOP_TO_IMETHOD.values())
    + list(builtin_modules.UNARYOP_TO_METHOD.values()))


def literal_home(t: TpyType, other: TpyType,
                 other_effective: TpyType) -> TpyType | None:
    """The type numeric literal operand `t` takes beside the operator's
    other operand `other` (of effective type `other_effective`), as NumPy's
    weak scalars do: beside a `float` / `float32` that type, always; beside
    a fixed int an int literal the fixed type when the coercion row admits
    its value, beside an `int` an `int`; an int literal beside a float
    literal is a `float`. None when it has no home there and is priced at
    its own (the default int width, `float`), as a call argument is."""
    lit = numeric_literal_type(t)
    if lit is None:
        return None
    beside = numeric_literal_type(other)
    if isinstance(beside, FloatLiteralType):
        return FLOAT if isinstance(lit, IntLiteralType) else None
    if isinstance(beside, IntLiteralType):
        return None
    if is_any_float_type(other_effective):
        return other_effective
    if not isinstance(lit, IntLiteralType) or not (
            is_fixed_int_type(other_effective) or is_big_int_type(other_effective)):
        return None
    if coercion_refuses_value(lit, other_effective, CoercionContext.ARG):
        return None
    return other_effective


def _literal_beside(t: TpyType, effective: TpyType, other: TpyType,
                    other_effective: TpyType) -> TpyType:
    """The effective type of operand `t` next to `other` for the record
    lookup: an int literal whose home there is a fixed int is of that type
    (`literal_home`); any other operand keeps its own."""
    home = literal_home(t, other, other_effective)
    return home if home is not None and is_fixed_int_type(home) else effective


def _answers_converted(operand: TpyType, param: TpyType) -> bool:
    """Whether a builtin type's dunder set answers with a winner that
    converts `operand` to its parameter `param`: a numeric literal
    (`numeric_literal_type`, the operand the literal pin renders at the
    parameter's own type), or a `Literal[...]` value converted to its own
    base type. Converting any other value is left to the resolver's later
    steps, so `n32 + big` is an `int` there, not a narrowed `int32`."""
    return (numeric_literal_type(operand) is not None
            or converts_literal_to_base(operand, param))


def _upcasts_optional(operand: TpyType, param: TpyType) -> bool:
    """Whether `operand` is an Optional of a class at a parameter that is
    one of another class. The operator reads the operand through its None
    check, so it has no whole Optional to pass there."""
    held, slot = unwrap_qualifiers(operand), unwrap_qualifiers(param)
    return (isinstance(held, OptionalType) and isinstance(slot, OptionalType)
            and held.uses_pointer_repr() and slot.uses_pointer_repr()
            and not same_class(unwrap_qualifiers(held.inner),
                               unwrap_qualifiers(slot.inner)))


def _operand_exprs(loc_node: object) -> tuple[TpyExpr | None, TpyExpr | None]:
    """The (left, right) operand expressions of the operator `loc_node`
    spells: a binary operator's, an augmented assignment's target and
    value; None for an operand it does not spell."""
    if isinstance(loc_node, TpyBinOp):
        return loc_node.left, loc_node.right
    if isinstance(loc_node, TpyAugAssign):
        return loc_node.target, loc_node.value
    return None, None


class OperatorAmbiguity(NamedTuple):
    """A dunder set whose ranking ties at the top for the operand -- a
    call's "Ambiguous overload" answer, returned as a value: a caller that
    probes the resolver speculatively goes on, the one that decides the
    operator raises it (`ExpressionAnalyzer.decide_operator`)."""
    method_name: str
    candidates: tuple[FunctionInfo, ...]


class RankedDunder(NamedTuple):
    """The variant a dunder set answers with: the method, the substitution
    to apply to it, and whether its call passes the receiver const so C++
    runs it (`pins_const_receiver`)."""
    method: FunctionInfo
    subst: dict[str, TpyType | int]
    const_receiver: bool = False


class DunderStep(NamedTuple):
    """One step of an operator's resolution (`binop_steps`): the dunder
    set asked, the operand it is ranked for (at its literal `home` beside
    the other operand when it has one), the receiver's substitution, the
    receiver as written (its kind ranks) and as resolved at (`effective`),
    and how the answer renders."""
    overloads: list[FunctionInfo]
    operand: TpyType
    subst: dict[str, TpyType | int]
    receiver: TpyType
    receiver_expr: TpyExpr | None
    effective: TpyType
    home: TpyType | None = None
    left_wrapper: str = "{expr}"
    right_wrapper: str = "{expr}"
    is_reverse: bool = False
    promotion: FunctionInfo | None = None
    widens_operand: bool = False


def _type_entries(subst: dict[str, TpyType | int]) -> dict[str, TpyType]:
    """The entries of a receiver substitution a type substitution applies
    (an int-kind arg such as `N` has no type to put in its place)."""
    return {k: v for k, v in subst.items() if isinstance(v, TpyType)}


def _ranked_pair(found: 'RankedDunder | OperatorAmbiguity | None'
                 ) -> 'tuple[FunctionInfo, dict[str, TpyType | int]] | None':
    """A ranked winner as `refuse_bound_kept_out` takes it; a tie or no
    answer is none."""
    return ((found.method, found.subst) if isinstance(found, RankedDunder)
            else None)


class OperatorResolver:
    """Resolves binary and unary operators using the type registry."""

    def __init__(
        self, ctx: SemanticContext,
        type_ops: 'TypeOperations', protocols: 'ProtocolCheckerObj',
        compat: 'TypeCompatibility',
    ):
        self.ctx = ctx
        self.type_ops = type_ops
        # Used to enforce class-shadowed method type-param bounds at dispatch.
        self.protocols = protocols
        self.compat = compat

    def check_class_bounds(
        self, method: FunctionInfo, receiver_type: TpyType,
        class_subst: dict[str, 'TpyType | int'], loc_node,
    ) -> None:
        """Raise if the receiver doesn't satisfy a class-shadowed method bound.

        Operator dispatch bypasses `_analyze_generic_method_call` (which runs
        the same check), so every resolve_* path must invoke this so the
        sema-level error matches what codegen's `requires` clause catches at
        C++ instantiation time.
        """
        violation = self.class_bound_violation(method, receiver_type,
                                               class_subst)
        if violation is not None:
            raise self.ctx.error(
                bound_violation_text(
                    method.name, violation, self.protocols,
                    builtin_owner=builtin_owned(
                        method, self.ctx.registry.find_record_by_qname)),
                loc_node)

    def class_bound_violation(
        self, method: FunctionInfo, receiver_type: TpyType,
        class_subst: dict[str, 'TpyType | int'],
    ) -> 'tuple[str, TpyType, TpyType] | None':
        """The class-shadowed method bound the receiver misses, as
        (param, bound, concrete), or None."""
        # The bound as declared: a substituted view no longer lists the
        # class-shadowed params it bound.
        method = method.root
        # Cheap method-level guard first: short-circuits the common case
        # (every operator dispatch where the matched method has no bounds).
        if not method.type_param_bounds:
            return None
        # readonly[Box[T]] conforms to any protocol Box[T] does -- mirror that
        # unwrap here so the bound check operates on the inner record.
        record = self.ctx.registry.get_record_for_type(unwrap_readonly(receiver_type))
        if record is None:
            return None
        # The class whose params the bound shadows: the receiver's own, or
        # the ancestor an inherited dunder comes from, whose params bind
        # through the receiver's (`class GL[U](list[U])`: list's `T` is `U`).
        found = self.ctx.registry.mro_method_definer(record, method.name)
        if found is not None:
            owner_type, record = found
            if owner_type is not None:
                class_subst = self.protocols.ancestor_subst_at(
                    self.protocols.get_parent_type_subst(owner_type, record),
                    class_subst)
        if not record.type_params:
            return None
        return find_method_class_param_bound_violation(
            method, record.type_params, class_subst, self.protocols)

    def _resolve_pending_types(self, tpy_type: TpyType) -> TpyType:
        """Resolve pending/structural types (PendingListType, LiteralType).

        Preserves IntLiteralType for flexible overload matching.
        """
        if isinstance(tpy_type, PendingContainerType):
            return tpy_type.spelled(tpy_type.parts())
        if isinstance(tpy_type, LiteralType):
            return tpy_type.base_type
        return tpy_type

    def get_effective_type_for_binop(self, tpy_type: TpyType) -> TpyType:
        """Fully resolve type for registry lookup (also resolves IntLiteralType/FloatLiteralType)."""
        tpy_type = unwrap_ref_type(tpy_type)
        if isinstance(tpy_type, OwnType):
            tpy_type = tpy_type.wrapped
        if isinstance(tpy_type, IntLiteralType):
            return self.ctx.default_int_for_literal(tpy_type)
        if isinstance(tpy_type, FloatLiteralType):
            return FLOAT
        if isinstance(tpy_type, LiteralType):
            return tpy_type.base_type
        return self._resolve_pending_types(tpy_type)

    def _computing_class(self, operand: TpyType, op: str) -> TpyType:
        """The type whose dunders answer `op` at `operand`: a readonly
        record's own, as at the explicit call, which picks and checks the
        variant by the receiver's access. A comparison keeps the route it
        has on a readonly record (BUGS.md#compare-subclass-reflected-priority),
        and `**` its refusal (BUGS.md#user-record-pow-renders-std-pow)."""
        shape = repr_shape(operand)
        if (readonly_access(operand) and answers_as_call(shape)
                and op not in builtin_modules.COMPARE_TO_REFLECTED_METHOD
                and op != "**"):
            return shape
        return self.get_effective_type_for_binop(operand)

    def _build_type_subst(
        self, receiver_type: TpyType, arg_effective: TpyType,
    ) -> dict[str, TpyType | int]:
        """Build type param substitution from a concrete receiver type,
        int-kind args included (`N` of an `ArrayList[T, N]` receiver);
        `_type_entries` is the part a type substitution applies.

        When the receiver has IntLiteralType element(s), adapts to the arg's
        concrete element type if available, otherwise resolves to default int.
        """
        full = self.type_ops.build_type_substitution(receiver_type)
        subst: dict[str, TpyType | int] = {
            k: v for k, v in full.items() if isinstance(v, TpyType)}
        if not subst:
            return dict(full)
        arg_params = builtin_modules.extract_type_params(arg_effective)
        for name, typ in list(subst.items()):
            if isinstance(typ, (IntLiteralType, FloatLiteralType)):
                arg_val = arg_params.get(name)
                if arg_val is not None and not isinstance(arg_val, (IntLiteralType, FloatLiteralType)):
                    subst[name] = arg_val
                else:
                    subst[name] = resolve_int_literals(typ, self.ctx.default_int_for_literal)
            else:
                subst[name] = resolve_int_literals(typ, self.ctx.default_int_for_literal)
        return {**full, **subst}

    def _rank_step(
        self, step: DunderStep,
        overloads: 'list[FunctionInfo] | None' = None,
    ) -> RankedDunder | OperatorAmbiguity | None:
        """`rank_dunder_set` for one step's operand. A numeric literal
        operand ranks at its `home` beside the other operand when it has
        one. A record's set answers as the call does (`answers_as_call`),
        an Optional's upcast aside (`_upcasts_optional`); any other answers
        when the winner takes the operand as it is, or converts it as
        `_answers_converted` admits. Either leaves any other conversion to
        the later steps, as it does a tie fewer than two of whose candidates
        would answer. The set ranked is `overloads`, by default the step's
        applicable variants (`step_overloads`)."""
        operand = step.operand
        arg = step.home if step.home is not None else operand
        as_call = answers_as_call(step.receiver)
        return self.rank_dunder_set(
            self.step_overloads(step) if overloads is None else overloads,
            [arg], step.subst, step.receiver, step.receiver_expr,
            admits=lambda m, strict: (
                not _upcasts_optional(operand, m.params[0].type)
                and (strict or as_call
                     or _answers_converted(operand, m.params[0].type))))

    def step_overloads(self, step: DunderStep) -> list[FunctionInfo]:
        """The variants of `step`'s set applicable at its receiver
        (`applicable_overloads`)."""
        return self.applicable_overloads(step.overloads, step.effective,
                                         step.subst)

    def applicable_overloads(
        self, overloads: list[FunctionInfo], receiver: TpyType,
        subst: dict[str, 'TpyType | int'],
    ) -> list[FunctionInfo]:
        """The variants of a dunder set applicable at `receiver`: those
        whose class-shadowed bounds it meets (`class_bound_violation`)."""
        return [m for m in overloads
                if self.class_bound_violation(m, receiver, subst) is None]

    def refuse_bound_kept_out(
        self, overloads: list[FunctionInfo], applicable: list[FunctionInfo],
        receiver: TpyType,
        rank: Callable[[list[FunctionInfo]],
                       'tuple[FunctionInfo, dict[str, TpyType | int]] | None'],
        loc_node: object,
    ) -> None:
        """After the `applicable` variants of `overloads` answered nothing:
        the variant `rank` picks from the whole set, when a class-shadowed
        bound kept it out, is refused naming the bound
        (`check_class_bounds`), as the call to it alone is. A tie or no
        winner there (`rank` answers None, never raises) refuses nothing:
        the caller goes on as if no bound applied."""
        if len(applicable) == len(overloads):
            return
        found = rank(overloads)
        if found is not None:
            self.check_class_bounds(found[0], receiver, found[1], loc_node)

    def rank_dunder_set(
        self, overloads: list[FunctionInfo], args: list[TpyType],
        type_subst: dict[str, TpyType | int],
        receiver: TpyType, receiver_expr: TpyExpr | None,
        admits: Callable[[FunctionInfo, bool], bool] | None = None,
    ) -> RankedDunder | OperatorAmbiguity | None:
        """Rank one dunder set for the arguments `args` as the named call
        to it ranks the set (`call_ranking`): the receiver's type
        params substituted (int-kind ones included), its kind the ranking's
        first component (`rank_overload_candidates`), the method's own type
        params inferred from the arguments. `admits(variant, strict)` says
        whether a set that does not answer as the call (a builtin type's)
        answers with that winner; a tie answers when at least two tied
        candidates would. Returns the winner, with whether its call pins
        the receiver const (`pins_const_receiver`), or the tie as a
        value."""
        shape = CallShape(len(args))
        cands = filter_receiver_overloads(
            [m for m in overloads if shape.binding(m) is not None],
            is_consuming_receiver=False)
        if not cands:
            return None
        ranking = call_ranking(self.ctx, self.protocols, self.type_ops,
                               self.compat)
        views = [self.type_ops.substitute_method_type_params(m, type_subst)
                 if type_subst else m for m in cands]
        readonly = receiver_is_readonly(self.ctx, receiver_expr, receiver)
        try:
            pick = ranking.rank(views, args, is_readonly_receiver=readonly)
        except OverloadAmbiguityError as e:
            tied = tuple(c for c in e.candidates
                         if admits is None or admits(c, not e.converted))
            return (OperatorAmbiguity(cands[0].name, tied)
                    if len(tied) > 1 else None)
        if pick.winner is None:
            return None
        if admits is not None and not admits(views[pick.winner],
                                             pick.winner in pick.strict):
            return None
        found = self.bind_winner(cands[pick.winner], type_subst, pick.subst)
        if found is None:
            return None
        return found._replace(const_receiver=pins_const_receiver(
            cands[pick.winner], cands))

    def bind_winner(
        self, method: FunctionInfo,
        type_subst: dict[str, TpyType | int],
        ranked: 'dict[str, TpyType] | None',
    ) -> RankedDunder | None:
        """The ranked winner with its substitution: the receiver's type
        params, and a type param of the method's own as the ranking bound
        it from the arguments (`ranked`, `OverloadPick.subst`; a
        class-shadowed name stays the class's), int-kind ones included.
        None when the ranking bound not every one of them."""
        bind = dict(type_subst)
        own_params = [tp for tp in method.type_params if tp not in type_subst]
        if not own_params:
            return RankedDunder(method, bind)
        if ranked is None or any(tp not in ranked for tp in own_params):
            return None
        return RankedDunder(method, {**bind, **{tp: ranked[tp]
                                                for tp in own_params}})

    def _resolve_steps(
        self, steps: Iterable[DunderStep], loc_node,
    ) -> ResolvedBinop | OperatorAmbiguity | None:
        """The first of `steps` whose set answers, resolved; a tie in a set
        is the answer. When none answers, a variant only a class-shadowed
        bound kept out of a step (`step_overloads`) is refused naming the
        bound (`check_class_bounds`), as the call to it alone is."""
        asked = list(steps)
        found = self._first_answer(asked)
        if found is not None:
            return found
        for step in asked:
            self.refuse_bound_kept_out(
                step.overloads, self.step_overloads(step), step.effective,
                lambda ms, step=step: _ranked_pair(self._rank_step(step, ms)),
                loc_node)
        return None

    def _first_answer(self, steps: Iterable[DunderStep],
                      ) -> ResolvedBinop | OperatorAmbiguity | None:
        for step in steps:
            found = self._rank_step(step)
            if isinstance(found, OperatorAmbiguity):
                return found
            if found:
                return self._make_resolved(found, step)
        return None

    def recorded_binop(self, left: Operand, op: str, right: Operand, *,
                       subclass_first: bool = True) -> ResolvedBinop | None:
        """The function Python runs for `left op right`, over settled
        operands: every step and every dunder asked, nothing reported."""
        def received(step: DunderStep) -> DunderStep:
            receiver, argument = ((right, left) if step.is_reverse
                                  else (left, right))
            if receiver.readonly and step.promotion is None:
                step = step._replace(receiver=ReadonlyType(step.receiver))
            if argument.literal is not None:
                step = step._replace(operand=argument.literal)
            return step
        found = self._first_answer(
            received(step)
            for step in self.binop_steps(left.type, op, right.type,
                                         subclass_first=subclass_first))
        return found if isinstance(found, ResolvedBinop) else None

    def recorded_membership(self, haystack: Operand,
                            needle: Operand) -> ResolvedBinop | None:
        """The `__contains__` variant that answers `needle in haystack`,
        ranked as the explicit call is, over settled operands and with
        nothing reported (`recorded_binop`)."""
        typ = haystack.type
        overloads = self.dunder_overloads(
            self.ctx.registry.get_record_for_type(typ), "__contains__")
        step = DunderStep(
            overloads, needle.argument, self._build_type_subst(typ, needle.type),
            ReadonlyType(typ) if haystack.readonly else typ, None, typ,
            is_reverse=True)
        found = self.rank_dunder_set(self.step_overloads(step), [step.operand],
                                     step.subst, step.receiver, None)
        return (self._make_resolved(found, step)
                if isinstance(found, RankedDunder) else None)

    def _make_resolved(self, found: RankedDunder,
                       step: DunderStep) -> ResolvedBinop:
        """Create ResolvedBinop with type params substituted in method signature."""
        method, full_subst = found.method, found.subst
        type_subst = _type_entries(full_subst)
        receiver_type = step.effective
        if full_subst:
            method = self.type_ops.substitute_method_type_params(
                method, full_subst)
        # Unwrap Ref from return type -- Ref is a codegen-level concern,
        # sema expression types should not carry it.
        ret = unwrap_ref_type(method.return_type)
        if ret is not method.return_type:
            method = dc_replace(method, return_type=ret, canonical_fi=method.root)
        if type_subst:
            # Rebuild receiver_type from subst to resolve IntLiteralType elements
            # (a literal receiver like [10, 20] carries IntLiteralType inner types
            # that must not leak into codegen's receiver render).
            # Use inner_types() as the source of truth for the reconstruction -- it
            # defines exactly how many (and which) inner types the type has. params_map
            # may have more entries (e.g. Tspan for PtrType), but with_inner_types only
            # accepts len(inner_types()) values.
            inner = receiver_type.inner_types()
            if inner:
                params_map = builtin_modules.extract_type_params(receiver_type)
                param_names = list(params_map.keys())
                new_inner = tuple(
                    type_subst.get(param_names[i], inner[i]) if i < len(param_names) else inner[i]
                    for i in range(len(inner))
                )
                receiver_type = receiver_type.with_inner_types(new_inner)
        return ResolvedBinop(
            method=method,
            left_wrapper=step.left_wrapper,
            right_wrapper=step.right_wrapper,
            is_reverse=step.is_reverse,
            receiver_type=receiver_type,
            promotion=step.promotion,
            widens_operand=step.widens_operand,
            const_receiver=found.const_receiver,
        )

    def received_params(self, result: ResolvedBinop) -> list[ParamInfo]:
        """The resolved dunder's operand parameter as its explicit call
        receives the operand: the view's, bound at the receiver's type args
        (int-kind ones included, `N` of an `ArrayList[T, N]` receiver)."""
        return result.method.params[:1]

    def dunder_overloads(self, record: RecordInfo | None, name: str, *,
                         printed: bool = False) -> list[FunctionInfo]:
        """The overloads of dunder `name` on `record` as its explicit call
        finds them: the record's own, else the nearest parent's
        (`ProtocolChecker.lookup_record_method_overloads`), with the
        parent's type params substituted as the child spells them.
        `printed`: as the lowering prints the operator, which knows none of
        a builtin's hidden ones (`FunctionInfo.hidden_from_operators`),
        inherited or not."""
        if record is None:
            return []
        overloads, parent_subst = self.protocols.lookup_record_method_overloads(
            record, name)
        if parent_subst:
            overloads = [self.type_ops.substitute_method_type_params(m, parent_subst)
                         for m in overloads]
        if printed:
            overloads = [m for m in overloads if not m.hidden_from_operators]
        return overloads

    def receiver_dunders(self, record: RecordInfo | None, name: str, *,
                         printed: bool = False) -> list[FunctionInfo]:
        """The overloads answering dunder `name` at one receiver: its own
        (`dunder_overloads`), and for a `__ne__` it does not define, its
        `__eq__`, which `object.__ne__` negates -- so `l != r` asks `l`
        before the reflected `r.__ne__`, as Python does."""
        overloads = self.dunder_overloads(record, name, printed=printed)
        if not overloads and name == "__ne__":
            overloads = self.dunder_overloads(record, "__eq__",
                                              printed=printed)
        return overloads

    def forward_dunders(self, left_type: TpyType, op: str, *,
                        printed: bool = False) -> list[FunctionInfo]:
        """The overloads `resolve_binop` tries first for `left op right`:
        the left operand's own dunder (`left.__add__`)."""
        method_name = builtin_modules.BINOP_TO_METHOD.get(op)
        if not method_name:
            return []
        record = self.ctx.registry.get_record_for_type(
            self.get_effective_type_for_binop(left_type))
        return self.receiver_dunders(record, method_name,
                                     printed=printed)

    def resolve_binop(
        self, left_type: TpyType, op: str, right_type: TpyType,
        loc_node=None,
    ) -> ResolvedBinop | OperatorAmbiguity | None:
        """The operator as the lowering prints it: the first of its steps
        (`binop_steps`) that answers, a builtin's hidden dunders not
        asked, with the fact that an int literal operand made the
        operation compute in `int` (`ResolvedBinop.wide_literal`). A
        comparison's left operand is always asked first: which of the two
        Python asks can hang on the left object's class at run time, and
        only the record says so (`Comparison.left_first`).

        Handles both builtin types and user-defined types with dunder methods.
        User-defined methods have cpp_template set to C++ operator syntax.

        Generic methods (e.g. list[T].__add__) have their type params substituted
        based on the receiver's concrete element type.
        """
        result = self._resolve_steps(
            self.binop_steps(left_type, op, right_type, loc_node,
                             subclass_first=False, printed=True),
            loc_node)
        # A comparison computes no value: a literal compares by value.
        if (isinstance(result, ResolvedBinop)
                and op in builtin_modules.BINOP_TO_RMETHOD):
            wide = (self._wide_literal(left_type, right_type)
                    or self._wide_literal(right_type, left_type))
            if wide is not None:
                result = dc_replace(result, wide_literal=wide)
        return result

    def _wide_literal(self, t: TpyType, other: TpyType) -> IntLiteralType | None:
        """`t` when it is an int literal outside the default int that has no
        home beside fixed-width `other` (`literal_home`), else None."""
        if not isinstance(t, IntLiteralType) or t.value is None:
            return None
        other_effective = self.get_effective_type_for_binop(other)
        if not is_fixed_int_type(other_effective):
            return None
        if literal_home(t, other, other_effective) is not None:
            return None
        return t if is_big_int_type(self.ctx.default_int_for_literal(t)) else None

    def binop_steps(
        self, left_type: TpyType, op: str, right_type: TpyType,
        loc_node=None, *, subclass_first: bool = True,
        printed: bool = False,
    ) -> Iterator[DunderStep]:
        """The steps `left op right` tries, in order:
        0. a comparison whose right operand is of a strict subclass of the
           left's class: right's reflected comparison (`right.__gt__(left)`),
           inherited or its own; skipped without `subclass_first`
        1. left.__add__(right) - direct match
        2. If left has __int__ returning right's type, promote left and use right's __add__
        3. right.__radd__(left) - reverse operator; for a comparison, a
           record right operand's reflected comparison (`right.__gt__(left)`)
        4. If right has __int__ returning left's type, promote right and use left's __add__
        5. Two fixed ints of different types: the operand a slot of the other's
           type would accept converts, and the wider type's operator applies
           (arithmetic and bitwise only: shifts' counts do not widen into the
           left type, and comparisons compare mixed widths already)
        """
        method_name = builtin_modules.BINOP_TO_METHOD.get(op)
        rmethod_name = builtin_modules.BINOP_TO_RMETHOD.get(op)
        if not method_name:
            return

        # Get effective types (IntLiteralType -> configured default int type,
        # PendingListType -> ListType)
        left_effective = self._computing_class(left_type, op)
        right_effective = self._computing_class(right_type, op)
        if (readonly_access(left_type) or readonly_access(right_type)) and (
                self._right_answers_too(left_type, left_effective, op,
                                        right_type, right_effective)):
            left_effective = self.get_effective_type_for_binop(left_type)
            right_effective = self.get_effective_type_for_binop(right_type)
        # A numeric literal ranks at its home beside the other operand.
        left_home = literal_home(left_type, right_type, right_effective)
        right_home = literal_home(right_type, left_type, left_effective)
        # A literal has no width of its own: beside a fixed int it is that
        # type, so the fixed side's operator applies whichever side the
        # literal is on (`1 << k` with `k: int64` shifts an int64).
        left_effective = _literal_beside(left_type, left_effective, right_type, right_effective)
        right_effective = _literal_beside(right_type, right_effective, left_type, left_effective)

        left_record = self.ctx.registry.get_record_for_type(left_effective)
        right_record = self.ctx.registry.get_record_for_type(right_effective)

        # Build type substitution maps for generic types (e.g. list[T] -> list[int32])
        left_subst = self._build_type_subst(left_effective, right_effective)
        right_subst = self._build_type_subst(right_effective, left_effective)

        # Each operand is ranked as analyzed: an undecided container as it
        # is, a `Literal[...]` as a literal.
        left_arg = unwrap_ref_type(left_type)
        right_arg = unwrap_ref_type(right_type)
        left_expr, right_expr = _operand_exprs(loc_node)

        compare_reflected = builtin_modules.COMPARE_TO_REFLECTED_METHOD.get(op)

        # 0. Python asks a right operand of a strict subclass first.
        if subclass_first and self.right_is_subclass(left_type, op,
                                                     right_type):
            yield DunderStep(
                self.receiver_dunders(right_record, compare_reflected,
                                      printed=printed),
                left_arg, right_subst, right_type, right_expr,
                right_effective, left_home, is_reverse=True)

        # 1. Try direct: left.__add__(right)
        if left_record:
            yield DunderStep(self.forward_dunders(left_effective, op,
                                                  printed=printed),
                             right_arg, left_subst, left_type, left_expr,
                             left_effective, right_home)

        # 2. Try promoting left to right's type via __int__
        if left_record and right_record and not (
                receiver_is_readonly(self.ctx, left_expr, left_type)):
            int_overloads = self.dunder_overloads(left_record, "__int__")
            if int_overloads:
                int_method = int_overloads[0]
                promoted_type = int_method.return_type
                # Check if promoted type matches right's type
                if self.ctx.registry.get_record_for_type(promoted_type) == right_record:
                    yield DunderStep(
                        self.dunder_overloads(right_record, method_name,
                                              printed=printed),
                        right_arg, right_subst, promoted_type, None,
                        right_effective, right_home,
                        left_wrapper=int_method.cpp_template or "{expr}",
                        promotion=int_method)

        # 3. Try reverse: right.__radd__(left). A comparison asks a record
        # on the right for its reflected comparison (`3 < c` is
        # `c.__gt__(3)`); a builtin type's comparison has no reflected step.
        # A record on the left that defines the comparison would be asked
        # first; one whose dunder refuses the operand cannot be (Python
        # would still call it), so the reflected one does not answer.
        reflected = rmethod_name or (
            compare_reflected
            if answers_as_call(right_effective) and not (
                answers_as_call(left_effective)
                and self.receiver_dunders(left_record, method_name,
                                          printed=printed))
            else None)
        if right_record and reflected:
            yield DunderStep(self.receiver_dunders(right_record, reflected,
                                                   printed=printed),
                             left_arg, right_subst, right_type, right_expr,
                             right_effective, left_home, is_reverse=True)

        # 4. Try promoting right to left's type via __int__, then use left's operator
        if right_record and left_record and not (
                receiver_is_readonly(self.ctx, right_expr, right_type)):
            int_overloads = self.dunder_overloads(right_record, "__int__")
            if int_overloads:
                int_method = int_overloads[0]
                promoted_type = int_method.return_type
                # Check if promoted type matches left's type
                if self.ctx.registry.get_record_for_type(promoted_type) == left_record:
                    yield DunderStep(
                        self.dunder_overloads(left_record, method_name,
                                              printed=printed),
                        promoted_type, left_subst, left_type, left_expr,
                        left_effective,
                        right_wrapper=int_method.cpp_template or "{expr}",
                        promotion=int_method)

        # 5. Mixed fixed-width ints: operators use the slot relation, so the
        # conversion is the coercion row's own render. Comparisons (no
        # reflected dunder) already compare mixed widths natively.
        if rmethod_name and op not in ("<<", ">>"):
            if wrap := self._fixed_int_widening_wrap(right_effective, left_effective):
                yield DunderStep(
                    self.dunder_overloads(left_record, method_name),
                    left_effective, left_subst, left_type, left_expr,
                    left_effective, right_wrapper=wrap, widens_operand=True)
            elif wrap := self._fixed_int_widening_wrap(left_effective, right_effective):
                yield DunderStep(
                    self.dunder_overloads(right_record, method_name),
                    right_effective, right_subst, right_type, right_expr,
                    right_effective, left_wrapper=wrap, widens_operand=True)

    def _right_answers_too(self, left_type: TpyType, left: TpyType, op: str,
                           right_type: TpyType, right: TpyType) -> bool:
        """Whether an arithmetic operator may run another method than Python
        does because `right` has a reflected one, which a readonly operand
        gets no answer for. Python asks a strict subclass on the right first
        when it has its own, whatever that declares to take. And where `left`
        has the operator, or both are of one class, Python does not get to a
        reflected method, but C++ finds those of every ancestor, a hidden one
        included, and may run a mutating one on a readonly operand
        (BUGS.md#binop-forward-sema-reflected-friend-cpp)."""
        rmethod_name = builtin_modules.BINOP_TO_RMETHOD.get(op)
        if not (rmethod_name and answers_as_call(left)
                and answers_as_call(right)
                and (same_class(left, right)
                     or self.forward_dunders(left, op))):
            return False
        registry = self.ctx.registry
        record = registry.get_record_for_type(right)
        if self._strict_subclass(record, left):
            own, base = (registry.mro_method_definer(r, rmethod_name)
                         for r in (record, registry.get_record_for_type(left)))
            if own is not None and (base is None or own[1] is not base[1]):
                return True
        subst = _type_entries(self._build_type_subst(right, left))
        for cls, rec in ((right, record),
                         *((substitute_type_params_simple(t, subst), r)
                           for t, r in registry.iter_mro_entries(record))):
            reflected = self.dunder_overloads(rec, rmethod_name)
            if reflected and self._rank_step(DunderStep(
                    reflected, unwrap_ref_type(left_type),
                    self._build_type_subst(cls, left), right_type, None, cls)):
                return True
        return False

    def right_is_subclass(self, left_type: TpyType, op: str,
                          right_type: TpyType) -> bool:
        """Whether `op` is a comparison whose right operand is of a strict
        subclass of the left's class, which Python asks first."""
        return (op in builtin_modules.COMPARE_TO_REFLECTED_METHOD
                and self._strict_subclass(
                    self.ctx.registry.get_record_for_type(unwrap_readonly(
                        self.get_effective_type_for_binop(right_type))),
                    self.get_effective_type_for_binop(left_type)))

    def _strict_subclass(self, record: RecordInfo | None,
                         base: TpyType) -> bool:
        """Whether `record`'s class is a strict subclass of `base`'s, in
        Python's classes: one derived from `String` is a `str` too."""
        if record is None:
            return False
        base = self.python_class(unwrap_readonly(base))
        return (not same_class(self.python_class(record_owner(record)), base)
                and any(same_class(self.python_class(t), base) for t, _ in
                        self.ctx.registry.iter_mro_entries(record)))

    @staticmethod
    def python_class(t: TpyType) -> TpyType:
        """`t`, or the `str` / `bytes` Python has in its place: for a
        `String`, a view, a local whose storage is not decided yet."""
        if is_any_str_type(t):
            return STR
        if isinstance(t, PendingViewType):
            return t.family.owned_type
        return through_view(t)

    @staticmethod
    def _fixed_int_widening_wrap(narrow: TpyType, wide: TpyType) -> str | None:
        """The `{expr}` template converting fixed int `narrow` to fixed int
        `wide` when a `wide` slot would accept it, else None."""
        if not (is_fixed_int_type(narrow) and is_fixed_int_type(wide)):
            return None
        coercion = resolve_coercion(narrow, wide, None)
        if coercion is None or not coercion.widening_safe:
            return None
        template = context_free_wrap_template(coercion, narrow, wide)
        return template.replace("{0}", "{expr}") if template else None

    def resolve_aug_inplace(
        self, target_type: TpyType, op: str, value_type: TpyType,
        loc_node=None,
    ) -> ResolvedBinop | OperatorAmbiguity | None:
        """Resolve in-place augmented assignment operator (e.g. __iadd__, __ior__).

        Returns a ResolvedBinop whose method has a void return type and a cpp
        template that mutates {self} in place (e.g. tpy::set_update({self}, {0})).
        For user-defined methods, generates {self}.__iadd__({0}) call.
        """
        return self._resolve_steps(
            self.aug_inplace_steps(target_type, op, value_type, loc_node),
            loc_node)

    def aug_inplace_steps(
        self, target_type: TpyType, op: str, value_type: TpyType,
        loc_node=None,
    ) -> Iterator[DunderStep]:
        """The one step `target op= value` tries before the binary
        operator: the target's in-place dunder (`__iadd__`)."""
        method_name = builtin_modules.AUGOP_TO_IMETHOD.get(op)
        if not method_name:
            return
        target_effective = self.get_effective_type_for_binop(target_type)
        record = self.ctx.registry.get_record_for_type(target_effective)
        if not record:
            return
        yield DunderStep(
            self.dunder_overloads(record, method_name),
            unwrap_ref_type(value_type),
            self._build_type_subst(target_effective, value_type),
            target_type, _operand_exprs(loc_node)[0], target_effective,
            literal_home(value_type, target_type, target_effective))

    def get_aug_inplace_param_types(
        self, target_type: TpyType, op: str,
    ) -> list[TpyType]:
        """The parameter types of the in-place operator's variants, at the
        target's type args; empty when it defines none.

        Used to produce precise type mismatch errors when resolve_aug_inplace
        fails: "expected X, got Y" (or "expected X or Z") instead of a
        generic "not supported" error.
        """
        method_name = builtin_modules.AUGOP_TO_IMETHOD.get(op)
        if not method_name:
            return []

        target_effective = self.get_effective_type_for_binop(target_type)
        record = self.ctx.registry.get_record_for_type(target_effective)
        if not record:
            return []

        type_subst = _type_entries(
            self._build_type_subst(target_effective, target_effective))
        params = [m.params[0].type
                  for m in self.dunder_overloads(record, method_name)
                  if m.params]
        if type_subst:
            params = [substitute_type_params_simple(p, type_subst)
                      for p in params]
        return params

    def unaryop_result(self, operand_type: TpyType,
                       op: str) -> TpyType | None:
        """The type unary `op` gives on `operand_type`, as the expression
        analyzer types it (`resolve_unaryop`); None when none answers."""
        resolved = self.resolve_unaryop(operand_type, op)
        return resolved.method.return_type if resolved is not None else None

    def resolve_unaryop(
        self, operand_type: TpyType, op: str, loc_node=None,
    ) -> ResolvedUnaryop | None:
        """Resolve unary operator using registry."""
        method_name = builtin_modules.UNARYOP_TO_METHOD.get(op)
        if not method_name:
            return None

        effective_type = self._computing_class(operand_type, op)
        record = self.ctx.registry.get_record_for_type(effective_type)
        if record:
            # The C++ operator takes no defaulted parameter.
            overloads = [m for m in self.dunder_overloads(record, method_name)
                         if not m.params]
            subst = self._build_type_subst(effective_type, effective_type)
            applicable = self.applicable_overloads(overloads, effective_type,
                                                   subst)
            operand = (loc_node.operand if isinstance(loc_node, TpyUnaryOp)
                       else None)
            found = self.rank_dunder_set(applicable, [], subst, operand_type,
                                         operand)
            if isinstance(found, RankedDunder):
                return ResolvedUnaryop(
                    method=self.type_ops.substitute_method_type_params(
                        found.method, found.subst)
                    if found.subst else found.method,
                    receiver_type=effective_type,
                    const_receiver=found.const_receiver)
            self.refuse_bound_kept_out(
                overloads, applicable, effective_type,
                lambda ms: _ranked_pair(self.rank_dunder_set(
                    ms, [], subst, operand_type, operand)), loc_node)

        return None
