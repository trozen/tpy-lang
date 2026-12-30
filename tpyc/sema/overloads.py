"""
TurboPython Shared Overload Resolution

Unified type matching and overload resolution used across
operators, calls, methods, and module infrastructure.
"""

from __future__ import annotations
from enum import Enum
from collections.abc import Hashable
from typing import TYPE_CHECKING, Callable, Mapping, NamedTuple, Sequence

from ..typesys import (
    same_class, optional_payloads, pointer_repr_optional, drop_own_marker,
    TpyType, IntLiteralType, FloatLiteralType, FLOAT,
    TypeParamRef, FunctionInfo, ParamInfo, is_protocol_type,
    unwrap_readonly,
    PendingStrType, PendingViewType, LiteralType,
    PendingBytesType, TupleType, UnknownElementType, PendingContainerType,
    NominalType, PtrType, OwnType, ReadonlyType, RefType, CallableType, is_fn_type, VoidType, NoneType,
    OptionalType, UnionType,
    unwrap_ref_type, strip_own_type_args, ask_owning_slot,
    concrete_owning_slot_fits,
    is_callable_type, is_float_type, is_any_float_type,
    contains_type_param, contains_pending_leaf, type_param_names,
)
from ..type_def_registry import (
    is_fixed_int_type, is_big_int_type,
    is_str_type, is_bytes_type, is_str_category, is_bytes_category,
    int_traits_of, is_varargs,
)
from .arg_binding import ArgBinding, BindReject, CallSource, bind
from ..coercions import (resolve_coercion, CoercionContext, int_literal_fits_fixed_int,
                         literal_values_fit, OPTIONAL_WIDEN,
                         coercion_refuses_value, callable_fits,
                         callable_value_fits, Inherits)
from ..identity_map import IdentityMap
from .pending_num import is_open_container
from .protocols import ProtocolConformanceKind

if TYPE_CHECKING:
    from .context import SemanticContext
    from .protocols import ProtocolChecker as ProtocolCheckerObj
    from .type_ops import TypeOperations
    from .compatibility import TypeCompatibility
    ProtocolChecker = Callable[[TpyType, TpyType], bool]
    ProtocolClassifier = Callable[[TpyType, TpyType], 'ProtocolConformanceKind | None']
    DerefChecker = Callable[[TpyType], TpyType | None]
    # The MRO distance from a subclass to its base, None when the first
    # is no strict subclass of the second.
    SubclassChecker = Callable[[TpyType, TpyType], int | None]
    # Whether the argument receive takes an argument of the first type at a
    # parameter of the second (`TypeCompatibility`, an argument).
    ReceiveChecker = Callable[[TpyType, TpyType], bool]


class MatchTier(Enum):
    """Specificity of an argument's overload match.

    The integer ``value`` is the rank (lower = more specific) and doubles as
    an index into the per-tier count array in ``_score``. Not an ``IntEnum``
    so that stray int arithmetic or ``tier == 1`` comparisons don't silently
    type-check.
    """
    EXACT_CONCRETE = 1             # arg_inner == param_inner (or nominal-adjacent: IntLit->FixedInt, NoneType->Void, Callable->Fn, ...)
    EXACT_GENERIC_SHAPE = 2        # generic param with concrete outer shape: list[T] vs list[int32]
    SUBCLASS = 3                   # a subclass argument at a base-class param; cost = MRO distance
    PROTOCOL_EXPLICIT = 4          # protocol conformance via classify_protocol_conformance -> EXPLICIT
    PROTOCOL_STRUCTURAL = 5        # protocol conformance via classify_protocol_conformance -> STRUCTURAL
    GENERIC_PROTOCOL_EXPLICIT = 6  # generic over protocol param, explicit conformance
    GENERIC_PROTOCOL_STRUCTURAL = 7  # generic over protocol param, structural conformance
    GENERIC_WILDCARD = 8           # bare T / unconstrained generic
    # An argument the strict match refuses and a conversion accepts (the
    # conversion stage only). The converted count leads the rank
    # (`OverloadFit.rank`), so this slot never decides between candidates.
    CONVERTED = 9


_NUM_MATCH_TIERS = len(MatchTier)


# MatchTier enum is 1-indexed (EXACT_CONCRETE = 1), so score vectors drop slot 0.
_TIER_COUNTS_SIZE = _NUM_MATCH_TIERS + 1


class OverloadAmbiguityError(Exception):
    """Raised by ``rank_overload_candidates`` (and so ``CallRanking.resolve``)
    when several candidates with distinct signatures tie at the top of the
    ranking, in either stage.

    Callers with source-location context should catch this and re-raise as a
    proper ``SemanticError`` so the user sees the call site, not a bare
    traceback. Uncaught, the exception still carries the tied candidates so
    the default message is actionable.
    """
    def __init__(self, candidates: tuple[FunctionInfo, ...],
                 converted: bool = False):
        self.candidates = candidates
        # The tie is in the conversion stage: no candidate takes the
        # arguments as they are.
        self.converted = converted
        sigs = ", ".join(
            f"{c.name}({', '.join(str(p.type) for p in c.params)})"
            for c in candidates
        )
        super().__init__(f"Ambiguous overload: {sigs}")


class CallShape(NamedTuple):
    """How a call passes its arguments: how many positionally, the names of
    those passed by keyword in written order, and whether it unpacks a
    `**expr`. Every filter of an overload set by the call
    (`CallAnalyzer.admitted_overloads`, the pending-number gate) places
    them through the one binding (`bind`), as the ranking does, so they
    agree on which variants the call can reach and at which parameter."""
    positional: int
    keywords: tuple[str, ...] = ()
    double_star: bool = False

    def source(self) -> CallSource:
        """A source of this shape; `bind` reads no operand."""
        return CallSource((None,) * self.positional,
                          tuple((k, None) for k in self.keywords),
                          _UNPACKED if self.double_star else None)

    def binding(self, fn: FunctionInfo) -> ArgBinding | None:
        """How a call of this shape binds to `fn`; None when it does not."""
        bound = bind(self.source(), fn.params, fn.name)
        return None if isinstance(bound, BindReject) else bound

    def param_type(self, fn: FunctionInfo, at: int | str) -> TpyType | None:
        """The type of the parameter of `fn` the argument `at` (a position,
        or a keyword's name) of a call of this shape binds; None when it
        binds none, or the call does not bind to `fn`."""
        bound = self.binding(fn)
        i = bound.param_at(at) if bound is not None else None
        # A `**kwargs` field is the TypedDict construction's, no parameter's.
        if i is None or fn.params[i].is_kwargs:
            return None
        return fn.params[i].type


# The `**expr` of a `CallShape.source`, which `bind` only tests for.
_UNPACKED = object()


def shape_of(src: CallSource) -> CallShape:
    """The shape of a call written with `src`."""
    return CallShape(len(src.positional), tuple(k for k, _ in src.keywords),
                     src.double_star is not None)


def bound_evidence(overload: FunctionInfo, args: CallSource,
                   ) -> list[tuple[int, TpyType]] | BindReject:
    """The argument types `args` (a call's source with each operand's type
    in place of the node) bound to `overload`'s parameters: each with the
    parameter it binds, in parameter order (`ArgBinding.evidence`), or why
    they do not bind."""
    bound = bind(args, overload.params, overload.name)
    if isinstance(bound, BindReject):
        return bound
    return bound.evidence(args)


def operand_param_type(param: ParamInfo, *,
                       keep_readonly: bool = False) -> TpyType:
    """The type one argument meets at `param`: a `*args` element meets
    the pack's element type. Matching ignores the element's `readonly`;
    `keep_readonly` keeps it for a caller that asks whether the callee
    may write the argument."""
    ptype = param.type
    if param.is_variadic and is_varargs(unwrap_ref_type(ptype)):
        elem = unwrap_ref_type(ptype).type_args[0]
        return elem if keep_readonly else unwrap_readonly(elem)
    return ptype


def call_resolves_param(overload: FunctionInfo, index: int) -> bool:
    """Whether a call to `overload` resolves its parameter `index` from the
    arguments: one whose type as declared (`overload.root`, before any
    substitution) names one of the callee's own type parameters is
    inferred, so where it is a view (`Iterable[T]`) it decides an undecided
    container argument. Any other parameter is a declared slot -- a
    declared view converts per element and decides nothing -- whether or
    not the callee is generic."""
    declared = overload.root.params
    return (bool(overload.type_params) and index < len(declared)
            and contains_type_param(declared[index].type,
                                    set(overload.type_params)))


def call_resolves_params(overload: FunctionInfo) -> tuple[bool, ...]:
    """`call_resolves_param` for each parameter of `overload`."""
    return tuple(call_resolves_param(overload, i)
                 for i in range(len(overload.params)))


def _always_false_checker(arg: 'TpyType', param: 'TpyType') -> bool:
    return False


def _score(per_arg: tuple[tuple[MatchTier, int], ...]) -> tuple[tuple[int, ...], int]:
    """Score a per-arg tier vector: lower is better.

    Primary key is aggregate tier counts (higher tier-count at the strongest
    tier wins); secondary key is the summed cost -- an integer literal's
    distance from the default width, a subclass argument's MRO distance --
    so same-tier candidates prefer the nearest. Element widening is not
    here: it is its own earlier key (`OverloadFit.rank`).
    """
    counts = [0] * _TIER_COUNTS_SIZE
    total_cost = 0
    for tier, cost in per_arg:
        counts[tier.value] += 1
        total_cost += cost
    return (tuple(-c for c in counts[1:]), total_cost)


def _structural_match(arg: TpyType, param: TpyType, inherits: Inherits) -> bool:
    """Structural match with TypeParamRef as wildcard."""
    if isinstance(param, TypeParamRef):
        return True
    # Unwrap Ref, Own, Readonly from both sides (transparent for matching)
    arg = unwrap_ref_type(arg)
    param = unwrap_ref_type(param)
    if isinstance(param, TypeParamRef):
        return True
    if isinstance(arg, OwnType):
        arg = arg.wrapped
    if isinstance(param, ReadonlyType):
        return _structural_match(unwrap_readonly(arg), param.wrapped, inherits)
    arg = unwrap_readonly(arg)
    # Callable -> Fn: structurally compatible callable types
    if isinstance(arg, CallableType) and is_fn_type(param):
        return callable_fits(arg, param,
                             inherits=inherits,
                             wildcards=type_param_names(param))
    # None literal (NoneType) matches None annotation (VoidType)
    if isinstance(arg, NoneType) and isinstance(param, VoidType):
        return True
    if type(arg) != type(param):
        return False
    # Post-Phase-D all containers/primitives/records are NominalType; type()
    # equality alone passes list[int32] vs set[int32]. Require matching name
    # so structural recursion only fires for same-kind NominalType pairs.
    if isinstance(arg, NominalType) and not same_class(arg, param):
        return False
    # PtrType: readonly arg cannot match mutable param (would drop const)
    if isinstance(arg, PtrType) and isinstance(param, PtrType):
        if arg.is_readonly and not param.is_readonly:
            return False
    arg_inners = list(arg.inner_types())
    param_inners = list(param.inner_types())
    if len(arg_inners) != len(param_inners):
        return False
    if not arg_inners:
        return arg == param
    return all(_structural_match(a, p, inherits) for a, p in zip(arg_inners, param_inners))


class LiteralHomes(NamedTuple):
    """Where an int literal argument of a ranked call is at home: the
    default int width (`call_ranking`), or at a constructor of an integer
    type the type it builds (`CallRanking.at_home`). None defers to the
    default. A float literal is always at home in `float`."""
    int_home: TpyType | None = None


def _scalar_widening_cost(
    actual: TpyType,
    expected: TpyType,
    default_int_type: TpyType | None = None,
    homes: LiteralHomes | None = None,
) -> int:
    """Cost of widening ``actual`` to ``expected`` for a single type slot.

    Returns 0 when the types are identical and a positive distance when
    ``actual`` widens to ``expected``. Used as a secondary sort key inside a
    match tier so that e.g. ``list[int32]`` prefers ``Iterable[int32]`` over
    ``Iterable[int64]`` / ``Iterable[int]`` / ``Iterable[float]``.

    A numeric literal ranks from its home (`homes`, else the default int
    width for an ``IntLiteralType`` -- so a list of ``int`` literals under
    ``default_int=int32`` scores ``Iterable[int32]`` exactly like
    ``list[int32]`` does -- and ``float`` for a ``FloatLiteralType``); an
    unknown container element from ``default_int_type``. When that is
    None, IntLiteral comparisons fall back to the generic cross-type
    distance. Two Optionals rank by their payloads (`optional_payloads`).
    """
    actual, expected = optional_payloads(actual, expected)
    if actual == expected:
        return 0
    # IntLiteralType and UnknownElementType (empty-list literal): compute cost
    # as if widening from default_int_type. This matches the CPython
    # convention that ``sum([]) == 0`` (int) regardless of which numeric
    # overload is declared first in the stdlib.
    if isinstance(actual, (IntLiteralType, UnknownElementType)):
        home = (homes.int_home if homes is not None
                and homes.int_home is not None
                and isinstance(actual, IntLiteralType) else default_int_type)
        if home is None:
            return 1
        if expected == home:
            return 0
        return _scalar_widening_cost(home, expected, default_int_type)
    if isinstance(actual, FloatLiteralType):
        if expected == FLOAT:
            return 0
        return _scalar_widening_cost(FLOAT, expected, default_int_type)
    a_tr = int_traits_of(actual)
    e_tr = int_traits_of(expected)
    if is_big_int_type(actual):
        # From a BigInt (the home of an int literal under
        # `--default-int=BigInt`) the fixed widths are ordered, wider closer
        # and unsigned after signed of a width, then float, then float32.
        if e_tr is not None:
            return 1 + 2 * ((64 - e_tr.bits) // 8) + (0 if e_tr.signed else 1)
        if is_any_float_type(expected):
            return 17 if expected == FLOAT else 18
    if a_tr is not None and e_tr is not None:
        # Fixed-int -> fixed-int: bit-width gap, plus a small sign-flip penalty
        # so e.g. int32 -> int64 beats int32 -> uint64.
        gap = max(0, (e_tr.bits - a_tr.bits)) // 8
        sign_penalty = 1 if a_tr.signed != e_tr.signed else 0
        return max(1, gap) + sign_penalty
    if a_tr is not None and is_big_int_type(expected):
        return 8
    if a_tr is not None and is_any_float_type(expected):
        return 16
    if is_any_float_type(actual) and is_any_float_type(expected):
        return 1
    # Unknown shape -- treat as a single widening step.
    return 1


def _type_args_widening_cost(
    actual: TpyType,
    param: NominalType,
    default_int_type: TpyType | None = None,
    type_ops: 'TypeOperations | None' = None,
) -> int:
    """Aggregate widening cost between the type args ``actual`` instantiates
    protocol ``param`` with and ``param``'s own.

    Caller has already confirmed ``actual`` conforms to ``param``. The
    conformance gives the instantiation (`TypeOperations.protocol_type_args_of`:
    ``dict[int8, int32]`` is an ``Iterable[int8]``); where it gives none,
    the type-arg tuples are walked pairwise when they line up, and for
    single-element protocols ``actual.get_element_type()`` scores
    non-parameterised containers (``bytes``/``bytearray`` ->
    ``Iterable[uint8]``) by their baked-in element type. Returns 0 when no
    type-arg information is available.
    """
    if not isinstance(param, NominalType) or not param.type_args:
        return 0
    if isinstance(actual, PendingContainerType):
        # Ranked as the container it spells, so a dict literal is scored
        # as a dict is, never by its value type.
        actual = actual.spelled(actual.parts())
    actual_args: tuple[TpyType | None, ...] = ()
    conformed = (type_ops.protocol_type_args_of(actual, param)
                 if type_ops is not None else None)
    # A generic user record's declared protocol comes back unsubstituted
    # (`Iterable[T]` for a `Bag[int8]`); it says nothing about the elements.
    if (conformed is not None and len(conformed) == len(param.type_args)
            and not any(a is not None and contains_type_param(a)
                        for a in conformed)):
        actual_args = tuple(conformed)
    elif isinstance(actual, NominalType):
        actual_args = tuple(a for a in actual.type_args if isinstance(a, TpyType))
    elif isinstance(actual, TupleType):
        # Tuples collapse to a protocol over a single element type only when
        # all elements are identical; otherwise element-level widening is
        # not well-defined here.
        if actual.element_types and all(t == actual.element_types[0] for t in actual.element_types):
            actual_args = (actual.element_types[0],)
    # Fallback for single-element protocols where the actual's element type
    # isn't directly visible in type_args -- non-parameterised containers
    # (bytes/bytearray -> uint8) and PendingListType expose it via
    # get_element_type().
    if not actual_args and len(param.type_args) == 1 and hasattr(actual, 'get_element_type'):
        elem = actual.get_element_type()
        if elem is not None:
            actual_args = (elem,)
    if len(actual_args) != len(param.type_args):
        return 0
    total = 0
    for a, p in zip(actual_args, param.type_args):
        if a is None or not isinstance(p, TpyType):
            continue
        total += _scalar_widening_cost(a, p, default_int_type)
    return total


class ContainerLeaf(NamedTuple):
    """One numeric type position of an undecided container argument at an
    overload candidate's parameter: the cell that decides it, None when
    none does (a literal written in the call); the type it holds so far;
    the type the parameter wants there."""
    cell: Hashable | None
    held: TpyType
    wanted: TpyType


class ContainerMeet(NamedTuple):
    """How an undecided container argument meets one candidate's parameter
    (`_undecided_container_arm`): whether a call to that candidate alone
    would accept it, and if so its leaves as the parameter wants them."""
    accepted: bool
    leaves: tuple[ContainerLeaf, ...] = ()


def _undecided_container_arm(
    arg_type: TpyType, param_type: TpyType,
    type_ops: 'TypeOperations | None',
    decides_view: bool = False,
) -> ContainerMeet | None:
    """How an undecided container argument (`is_open_container`) meets a
    parameter that decides it: one that is no protocol and holds no type
    parameter, or -- `decides_view`, a parameter the call resolved
    (`call_resolves_param`) -- a view of it (`Iterable[int64]`). None when
    this is no such pair (another argument, a declared view, which converts
    per element and decides nothing, a parameter still naming a type
    parameter, or no query to ask). Nothing is decided."""
    param_inner = unwrap_ref_type(unwrap_readonly(param_type))
    if isinstance(param_inner, OwnType):
        param_inner = param_inner.wrapped
    if (type_ops is None or type_ops.pending_arg_leaves is None
            or not is_open_container(arg_type)
            or (is_protocol_type(param_inner) and not decides_view)
            or contains_type_param(param_inner)):
        return None
    leaves = type_ops.pending_arg_leaves(
        arg_type, param_type, is_protocol_type(param_inner))
    if leaves is None:
        return ContainerMeet(False)
    return ContainerMeet(True, tuple(ContainerLeaf(*leaf) for leaf in leaves))


def _container_fit(
    meets: 'list[ContainerMeet | None]',
    default_int_type: TpyType | None,
    type_ops: 'TypeOperations | None' = None,
) -> int | None:
    """A candidate's container widening -- the first key of its rank in
    every pass: the sum over its undecided container arguments' leaves of
    how far its parameters widen them, a cell counted once and cells tied
    both ways (one list under two names) as one. None when the candidate
    is not applicable: an argument it refuses, one cell (one local passed
    twice, two rows of one nested list) wanted at two types, or cells
    wanted at types they cannot hold together, which their owner answers
    (`TypeOperations.pending_wants_fit`: a local rebound to another, a row
    or an element stored from one into another)."""
    wanted: dict[Hashable, TpyType] = {}
    widens: dict[Hashable, int] = {}
    total = 0
    for meet in meets:
        if meet is None:
            continue
        if not meet.accepted:
            return None
        for leaf in meet.leaves:
            cost = _scalar_widening_cost(leaf.held, leaf.wanted,
                                         default_int_type)
            if leaf.cell is None:
                total += cost
            elif leaf.cell not in wanted:
                wanted[leaf.cell] = leaf.wanted
                widens[leaf.cell] = cost
            elif wanted[leaf.cell] != leaf.wanted:
                return None
    if (not wanted or type_ops is None
            or type_ops.pending_wants_fit is None):
        return total + sum(widens.values())
    groups = type_ops.pending_wants_fit(wanted)
    if groups is None:
        return None
    return total + sum(widens[first] for first in set(groups.values()))


def _upcast_distance(arg_type: TpyType, param_type: TpyType,
                     subclass_checker: 'SubclassChecker | None') -> int | None:
    """How far up its MRO an argument converts to its parameter: a
    subclass record at a base record, or a `Ptr` whose pointee does unless
    that would drop a const. None for any other pair. An owned base
    (`Own[Base]`) ranks like a borrowed one, so the variant Python would
    run is picked; the argument check then refuses the slicing move
    (BUGS.md#own-base-subclass-check-bare-record-only for its gaps)."""
    if subclass_checker is None:
        return None
    param_inner = param_type
    while isinstance(param_inner, (RefType, ReadonlyType, OwnType)):
        param_inner = param_inner.wrapped
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(arg_inner, OwnType):
        arg_inner = arg_inner.wrapped
    if isinstance(arg_inner, PtrType) and isinstance(param_inner, PtrType):
        if arg_inner.is_readonly and not param_inner.is_readonly:
            return None
        arg_inner = unwrap_readonly(arg_inner.pointee)
        param_inner = unwrap_readonly(param_inner.pointee)
    return subclass_checker(arg_inner, param_inner)


def _coercion_upcast_distance(arg_type: TpyType, param_type: TpyType,
                              subclass_checker: 'SubclassChecker | None'
                              ) -> int | None:
    """`_upcast_distance` in the conversion stage, which also passes a
    subclass record value at a pointer to its base."""
    distance = _upcast_distance(arg_type, param_type, subclass_checker)
    if distance is not None:
        return distance
    param_inner = unwrap_ref_type(unwrap_readonly(param_type))
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(param_inner, PtrType) and not isinstance(arg_inner, PtrType):
        return _upcast_distance(arg_type, param_inner.pointee, subclass_checker)
    return None


def _literal_value_cost(lit: LiteralType, param: TpyType,
                        default_int_type: TpyType | None,
                        homes: LiteralHomes | None) -> int | None:
    """How far a `Literal` value widens to a plain parameter it matches
    strictly (`_classify_strict_match`): its own base, or for an int set a
    fixed width holding every value -- the width its literals would take
    -- else None."""
    if lit.is_int_base() and is_fixed_int_type(param):
        # The base is the literals' default width, which need not hold them
        # (`Literal[3000000000]` over `int32`): the values decide the fit.
        if not literal_values_fit(lit, param):
            return None
        if lit.base_type == param:
            return 0
        return _scalar_widening_cost(lit.base_type, param, default_int_type,
                                     homes)
    if lit.base_type == param:
        return 0
    return None


def _classify_strict_match(
    arg_type: TpyType,
    param_type: TpyType,
    protocol_classifier: ProtocolClassifier | None = None,
    default_int_type: TpyType | None = None,
    type_ops: 'TypeOperations | None' = None,
    subclass_checker: 'SubclassChecker | None' = None,
    homes: LiteralHomes | None = None,
) -> tuple[MatchTier, int] | None:
    """Strict (no-coercion) match with specificity tier + widening cost.

    Returns ``(tier, cost)`` on success, ``None`` otherwise. ``cost`` is 0
    for exact element-type matches and grows with widening distance (used as
    a secondary sort key by ``resolve_overload_result``).
    """
    # Unwrap ReadonlyType, OwnType, RefType -- these are ownership/ref
    # qualifiers transparent for overload matching.
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(arg_inner, OwnType):
        arg_inner = arg_inner.wrapped
    param_inner = unwrap_ref_type(unwrap_readonly(param_type))
    if isinstance(param_inner, OwnType):
        param_inner = param_inner.wrapped
    if arg_inner == param_inner:
        return (MatchTier.EXACT_CONCRETE, 0)
    if isinstance(param_inner, LiteralType):
        return ((MatchTier.EXACT_CONCRETE, 0)
                if param_inner.admits(arg_inner) else None)
    # A `Literal` value at a plain parameter of its kind matches as a
    # subclass at its base does: behind a `Literal` parameter its set fits.
    if isinstance(arg_inner, LiteralType):
        cost = _literal_value_cost(arg_inner, param_inner, default_int_type,
                                   homes)
        if cost is not None:
            return (MatchTier.SUBCLASS, cost)
    # Every container a call to this candidate alone would accept is a
    # strict match; how far it widens is the candidate's own first key
    # (`_container_fit`), so it costs nothing here.
    meet = _undecided_container_arm(arg_type, param_type, type_ops)
    if meet is not None:
        return (MatchTier.EXACT_CONCRETE, 0) if meet.accepted else None
    # Only an unchanged callable is strict: a widened one ranks below it.
    if is_callable_type(arg_inner) and is_callable_type(param_inner):
        wildcards = type_param_names(param_inner)
        if (callable_fits(arg_inner, param_inner,
                          inherits=_always_false_checker,
                          exact=True, wildcards=wildcards)
                and callable_value_fits(arg_inner, param_inner,
                                        inherits=_always_false_checker,
                                        wildcards=wildcards)):
            return (MatchTier.EXACT_CONCRETE, 0)
    # A numeric literal matches strictly at its home (`_scalar_widening_cost`
    # 0: the default int width, `float` for a float literal) and an int
    # literal at any fixed width it fits, so range(stop: int32) takes
    # IntLiteralType(5) in the first pass. The cost is the distance from
    # the home, so str(IntLiteralType) picks the default-width overload
    # (int32) over the smallest-fitting one (int8).
    if isinstance(arg_inner, (IntLiteralType, FloatLiteralType)):
        cost = _scalar_widening_cost(arg_inner, param_inner, default_int_type,
                                     homes)
        if is_fixed_int_type(param_inner):
            if (isinstance(arg_inner, IntLiteralType)
                    and int_literal_fits_fixed_int(arg_inner, param_inner)):
                return (MatchTier.EXACT_CONCRETE, cost)
        elif cost == 0:
            return (MatchTier.EXACT_CONCRETE, 0)
    # None literal (NoneType) matches None type annotation (VoidType)
    if isinstance(arg_inner, NoneType) and isinstance(param_inner, VoidType):
        return (MatchTier.EXACT_CONCRETE, 0)
    # T -> Optional[T] and None -> Optional[T]
    if isinstance(param_inner, OptionalType):
        if isinstance(arg_inner, NoneType):
            return (MatchTier.EXACT_CONCRETE, 0)
        return _classify_strict_match(arg_inner, param_inner.inner, protocol_classifier, default_int_type,
                                      type_ops, subclass_checker, homes)
    # PendingViewType: same-family pending types match each other and their resolved types
    if isinstance(arg_inner, PendingViewType) and isinstance(param_inner, PendingViewType):
        if arg_inner.family is param_inner.family:
            return (MatchTier.EXACT_CONCRETE, 0)
    if isinstance(arg_inner, PendingStrType) and is_str_type(param_inner):
        return (MatchTier.EXACT_CONCRETE, 0)
    # PendingBytesType (unresolved bytes local) matches bytes params
    if isinstance(arg_inner, PendingBytesType) and is_bytes_type(param_inner):
        return (MatchTier.EXACT_CONCRETE, 0)
    if protocol_classifier is not None and is_protocol_type(param_inner):
        # Unwrap Own[T] from arg -- copy()-wrapped return values should still match
        # plain protocol params (Own is a caller-side ownership marker, not a new type).
        check_arg = arg_inner.wrapped if isinstance(arg_inner, OwnType) else arg_inner
        # The slot is asked as declared, so an owning iterator meets an
        # owning `Iterable[Own[Node]]` and no lending one; a lent
        # `list[Node]` meets the owning slot without its `Own` too (the
        # copy check copies its steps), and the closer of the two answers
        # ranks. The widening cost reads its element types.
        kind, _ = ask_owning_slot(
            param_inner, lambda slot: protocol_classifier(check_arg, slot),
            _conformance_rank)
        check_param = (strip_own_type_args(param_inner)
                       if isinstance(param_inner, NominalType) else param_inner)
        if kind is ProtocolConformanceKind.EXPLICIT:
            return (MatchTier.PROTOCOL_EXPLICIT,
                    _type_args_widening_cost(check_arg, check_param, default_int_type,
                                             type_ops))
        if kind is ProtocolConformanceKind.STRUCTURAL:
            return (MatchTier.PROTOCOL_STRUCTURAL, 0)
        return None
    # Non-protocol NominalType with Own[T] in type args: strip Own for overload matching.
    # Applies to any concrete container (e.g. dict[K, Own[V]]) not just DictType.
    # Copy warnings are emitted later by check_type_compatible.
    if (isinstance(param_inner, NominalType) and not is_protocol_type(param_inner)
            and any(isinstance(a, OwnType) for a in param_inner.inner_types())):
        return ((MatchTier.EXACT_CONCRETE, 0)
                if concrete_owning_slot_fits(arg_inner, param_inner) else None)
    distance = _upcast_distance(arg_type, param_type, subclass_checker)
    if distance is not None:
        return (MatchTier.SUBCLASS, distance)
    return None


def _conformance_rank(kind: 'ProtocolConformanceKind | bool | None') -> int:
    """An explicit conformance outranks a structural one, which outranks
    none."""
    if kind is ProtocolConformanceKind.EXPLICIT:
        return 2
    return 1 if kind else 0


def _bool_checker_to_classifier(
    protocol_checker: ProtocolChecker | None,
) -> ProtocolClassifier | None:
    """Wrap a bool ``protocol_checker`` as a classifier.

    Callers with only the bool API (`type_matches_strict`); conservatively
    report STRUCTURAL on a hit so tier info is never fabricated as EXPLICIT.
    """
    if protocol_checker is None:
        return None
    def _adapter(arg: TpyType, param: TpyType) -> ProtocolConformanceKind | None:
        return ProtocolConformanceKind.STRUCTURAL if protocol_checker(arg, param) else None
    return _adapter


def type_matches_strict(
    arg_type: TpyType,
    param_type: TpyType,
    protocol_checker: ProtocolChecker | None = None,
    type_ops: 'TypeOperations | None' = None,
) -> bool:
    """Strict type matching: exact equality or protocol conformance.

    Used for first-pass overload resolution where no coercions are desired.
    """
    result = _classify_strict_match(
        arg_type, param_type, _bool_checker_to_classifier(protocol_checker),
        type_ops=type_ops,
    )
    return result is not None


def _declared_tier(declared: TpyType,
                   instantiated: tuple[MatchTier, int]) -> tuple[MatchTier, int]:
    """The tier of a parameter declared with the callee's own type
    parameter, by the declared shape: a bare `T` is the wildcard, a protocol
    over `T` ranks as a generic protocol, any other shape (`list[T]`) as a
    generic shape. `instantiated` is the argument's match at the
    instantiated parameter, which decides applicability and the cost."""
    inspect = declared
    while isinstance(inspect, (RefType, ReadonlyType, OwnType)):
        inspect = inspect.wrapped
    tier, cost = instantiated
    if isinstance(inspect, TypeParamRef):
        return (MatchTier.GENERIC_WILDCARD, 0)
    if is_protocol_type(inspect):
        # An argument that is the instantiated protocol itself conforms
        # explicitly, as the classifier answers for it.
        if tier in (MatchTier.EXACT_CONCRETE, MatchTier.PROTOCOL_EXPLICIT):
            return (MatchTier.GENERIC_PROTOCOL_EXPLICIT, cost)
        return (MatchTier.GENERIC_PROTOCOL_STRUCTURAL, 0)
    return (MatchTier.EXACT_GENERIC_SHAPE, 0)


def _classify_generic_param_match(
    param_type: TpyType,
    arg_type: TpyType,
    inferred: dict[str, TpyType],
    type_ops: 'TypeOperations',
    protocol_classifier: ProtocolClassifier | None,
    default_int_type: TpyType | None = None,
) -> tuple[MatchTier, int]:
    """Tier + widening cost for a generic-overload param with ``TypeParamRef``,
    by its declared shape (`_declared_tier`); inference has already
    accepted the argument."""
    instantiated: tuple[MatchTier, int] = (MatchTier.EXACT_CONCRETE, 0)
    inspect = param_type
    while isinstance(inspect, (RefType, ReadonlyType, OwnType)):
        inspect = inspect.wrapped
    if is_protocol_type(inspect) and contains_type_param(inspect):
        instantiated = (MatchTier.PROTOCOL_STRUCTURAL, 0)
        substituted = type_ops.substitute_types(inspect, inferred)
        check_arg = unwrap_ref_type(unwrap_readonly(arg_type))
        if isinstance(check_arg, OwnType):
            check_arg = check_arg.wrapped
        if protocol_classifier is not None and is_protocol_type(substituted):
            kind = protocol_classifier(check_arg, substituted)
            if kind is ProtocolConformanceKind.EXPLICIT:
                instantiated = (MatchTier.PROTOCOL_EXPLICIT,
                                _type_args_widening_cost(check_arg, substituted,
                                                         default_int_type, type_ops))
    return _declared_tier(param_type, instantiated)


def type_matches_numeric(
    arg_type: TpyType,
    param_type: TpyType,
) -> bool:
    """Type matching for numeric operators and constructors.

    Handles IntLiteralType flexibility without triggering general type
    coercions (e.g., int32->BigInt promotion).

    - Exact equality
    - IntLiteralType matches IntLiteralType, any fixed-width int, BigInt, float, or float32
    """
    if arg_type == param_type:
        return True
    if isinstance(param_type, LiteralType):
        return param_type.admits(arg_type)
    if isinstance(arg_type, IntLiteralType):
        if is_fixed_int_type(param_type):
            return int_literal_fits_fixed_int(arg_type, param_type)
        if is_big_int_type(param_type) or isinstance(param_type, IntLiteralType):
            return True
        if is_float_type(param_type):
            return True
    if isinstance(arg_type, FloatLiteralType):
        if is_any_float_type(param_type):
            return True
    # T -> Optional[T]: unwrap Optional param and match inner type
    if isinstance(param_type, OptionalType):
        return type_matches_numeric(arg_type, param_type.inner)
    # Recursive container matching: e.g. make_list(IntLiteralType) vs make_list(int32).
    # Post-Phase-D all builtin containers share the NominalType class, so also
    # require matching name (list vs set etc. would otherwise both pass type()
    # equality and fall into the element-only check).
    if type(arg_type) == type(param_type):
        if isinstance(arg_type, NominalType):
            if arg_type.name != param_type.name:
                return False
        arg_elem = arg_type.get_element_type()
        param_elem = param_type.get_element_type()
        if arg_elem is not None and param_elem is not None:
            return type_matches_numeric(arg_elem, param_elem)
    return False


def type_matches_with_coercion(
    arg_type: TpyType,
    param_type: TpyType,
    protocol_checker: ProtocolChecker | None = None,
    deref_checker: DerefChecker | None = None,
    subclass_checker: SubclassChecker | None = None,
    type_ops: 'TypeOperations | None' = None,
    inherits: Inherits | None = None,
) -> bool:
    """Type matching allowing IntLiteral flexibility, protocols, and registered coercions.

    The applicability check of the conversion stage of overload resolution
    (`_converted_cell`), which hands it the argument's conversion target
    (`_conversion_target`), so an Optional parameter arrives here as its
    payload for a non-optional argument. A callable argument fits a
    callable parameter by `callable_value_fits` under `inherits`, and not
    at all without one.
    """
    # An undecided container is applicable here exactly when it is in the
    # strict pass (`_undecided_container_arm`).
    meet = _undecided_container_arm(arg_type, param_type, type_ops)
    if meet is not None:
        return meet.accepted
    # Unwrap ReadonlyType, OwnType, RefType from args -- mutable values match
    # readonly params, Own[T] variables match T params, and Ref[T] is transparent.
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(arg_inner, OwnType):
        arg_inner = arg_inner.wrapped
    param_inner = unwrap_ref_type(unwrap_readonly(param_type))
    # Own[T] param accepts T values (ownership marker, not a distinct type)
    if isinstance(param_inner, OwnType):
        param_inner = param_inner.wrapped
    if isinstance(param_inner, LiteralType):
        return param_inner.admits(arg_inner)
    if type_matches_numeric(arg_inner, param_inner):
        return True
    # None -> Optional[T]
    if isinstance(arg_inner, NoneType) and isinstance(param_inner, OptionalType):
        return True
    # PendingStrType matches any string type (str, String, StrView)
    if isinstance(arg_inner, PendingStrType) and is_str_category(param_inner):
        return True
    # PendingBytesType matches any bytes type (bytes, bytearray, BytesView)
    if isinstance(arg_inner, PendingBytesType) and is_bytes_category(param_inner):
        return True
    if protocol_checker and is_protocol_type(param_inner):
        # Unwrap Own[T] -- ownership marker, not a distinct type.
        # Mirrors the unwrapping in type_matches_strict.
        check_arg = arg_inner.wrapped if isinstance(arg_inner, OwnType) else arg_inner
        return protocol_checker(check_arg, param_inner)
    if (inherits is not None and is_callable_type(arg_inner)
            and is_callable_type(param_inner)
            and callable_value_fits(arg_inner, param_inner, inherits=inherits,
                                    wildcards=type_param_names(param_inner))):
        return True
    if resolve_coercion(arg_inner, param_inner, CoercionContext.ARG) is not None:
        return True
    if deref_checker:
        deref_target = deref_checker(arg_inner)
        if deref_target is not None and deref_target == param_inner:
            return True
    if _coercion_upcast_distance(arg_type, param_type, subclass_checker) is not None:
        return True
    # Non-protocol NominalType with Own[T] in type args: strip Own for overload matching.
    # Symmetric with the same block in type_matches_strict.
    if (isinstance(param_inner, NominalType) and not is_protocol_type(param_inner)
            and any(isinstance(a, OwnType) for a in param_inner.inner_types())):
        return concrete_owning_slot_fits(arg_inner, param_inner)
    return False


def _numeric_scalar(t: TpyType) -> bool:
    return (int_traits_of(t) is not None or is_big_int_type(t)
            or isinstance(t, IntLiteralType) or is_any_float_type(t))


def _bare_type(t: TpyType) -> TpyType:
    """`t` without its readonly / reference / `Own` qualifiers."""
    t = unwrap_ref_type(unwrap_readonly(t))
    return t.wrapped if isinstance(t, OwnType) else t


def _conversion_target(arg_inner: TpyType, param_type: TpyType) -> TpyType:
    """The type an argument converts to at `param_type`: the parameter
    without its qualifiers, and an optional one's payload unless the
    argument is optional or None itself."""
    target = _bare_type(param_type)
    if (isinstance(target, OptionalType)
            and not isinstance(arg_inner, (OptionalType, NoneType))):
        # The payload carries its own qualifiers (`Own[float32] | None`).
        target = _bare_type(target.inner)
    return target


def converts_literal_to_base(arg_type: TpyType, param_type: TpyType) -> bool:
    """Whether `arg_type` is a `Literal[...]` value whose conversion to
    `param_type` lands on the Literal's own base type (an optional
    parameter's payload included): the one conversion of a Literal value
    priced a step cheaper than any other (`_converted_cell`)."""
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(arg_inner, OwnType):
        arg_inner = arg_inner.wrapped
    return (isinstance(arg_inner, LiteralType)
            and _conversion_target(arg_inner, param_type) == arg_inner.base_type)


class _Conversion(NamedTuple):
    """How one argument converts to its parameter (`_converted_cell`)."""
    narrowing: int
    widening: int
    cost: int


_NO_CONVERSION = _Conversion(0, 0, 0)


class _Cell(NamedTuple):
    """One argument's cell at its parameter (`CallRanking.cell`): its tier
    and cost, and how it converts (nothing for a strict match)."""
    tier: MatchTier
    cost: int
    conversion: _Conversion


def _converted_cell(
    arg_type: TpyType, param_type: TpyType,
    protocol_checker: ProtocolChecker | None,
    deref_checker: DerefChecker | None,
    subclass_checker: SubclassChecker | None,
    default_int_type: TpyType | None,
    homes: LiteralHomes | None = None,
    inherits: Inherits | None = None,
) -> _Conversion | None:
    """How an argument the strict match refuses converts to its parameter,
    None when it does not: whether it narrows (a `narrows_checked` row: an
    integer into a fixed width that does not hold every value of its
    type), how far a numeric scalar converts (`_scalar_widening_cost`, a
    numeric literal from its home), and its cost -- a subclass's distance
    from its base (`_coercion_upcast_distance`), plus one for a `Literal[...]`
    value converted to a type other than its base. A literal its conversion row's
    `check_range` refuses (an int literal a fixed width cannot hold, a
    float literal float32 cannot) is no conversion there: the call would
    reject it after the pick."""
    arg_inner = unwrap_ref_type(unwrap_readonly(arg_type))
    if isinstance(arg_inner, OwnType):
        arg_inner = arg_inner.wrapped
    target = _conversion_target(arg_inner, param_type)
    if coercion_refuses_value(arg_inner, target, CoercionContext.ARG):
        return None
    if not type_matches_with_coercion(arg_type, target, protocol_checker,
                                      deref_checker, subclass_checker,
                                      inherits=inherits):
        return None
    row = resolve_coercion(arg_inner, target, CoercionContext.ARG)
    if row is OPTIONAL_WIDEN:
        # Priced by its payload, as the plain number (`_receive_price`).
        return None
    narrowing = int(row is not None and row.narrows_checked)
    widening = 0
    if _numeric_scalar(arg_inner) and _numeric_scalar(target):
        # Between two narrowing candidates the nearer slot wins too
        # (`bytearray.append(int32 | uint8)` with an int64 takes int32).
        widening = _scalar_widening_cost(arg_inner, target, default_int_type,
                                         homes)
    cost = _coercion_upcast_distance(arg_type, target, subclass_checker) or 0
    # A `Literal[...]` value converts to its own base type a step more
    # cheaply than to any other, so `Literal["r"]` at `str` / `String`
    # takes `str`.
    if isinstance(arg_inner, LiteralType):
        cost += int(not converts_literal_to_base(arg_inner, param_type))
    return _Conversion(narrowing, widening, cost)


class OverloadFit(NamedTuple):
    """A candidate's match (`_classify_overload`): its container widening
    (`_container_fit`), how many scalars the call narrows (an integer into
    a fixed-width parameter that does not hold all its values), how far its arguments' conversions widen them
    (the elements an explicit protocol match widens, a converted numeric
    scalar), and one cell per argument -- its tier (`CONVERTED` for one
    only a conversion accepts) with its cost (`_score`)."""
    widening: int
    narrowing: int
    conversion_widening: int
    per_arg: tuple[tuple[MatchTier, int], ...]
    # Per argument, how the callable parameter's declared result takes an
    # owned `Own[X]` result (`_owned_result_spellings`): it breaks a tie
    # only (`_owned_result_tiebreak`).
    owned_results: 'tuple[bool | None, ...]' = ()

    @property
    def converted(self) -> int:
        """How many arguments only a conversion accepts; a strict match
        converts none."""
        return sum(1 for tier, _ in self.per_arg if tier is MatchTier.CONVERTED)

    def rank(self) -> tuple[int, int, int, int, tuple[int, ...], int]:
        """Lower is better, one key for both stages: the fewest converted
        arguments, then the container widening -- an overload never
        widens a container another applicable one takes as it is -- the
        least narrowing, the least conversion widening, then the tier
        counts and the summed cost (`_score`). A strict match converts and
        narrows nothing, so the strict stage ranks on the rest. A tie left
        is broken by the owned callable results (`_owned_result_tiebreak`)."""
        return (self.converted, self.widening, self.narrowing,
                self.conversion_widening, *_score(self.per_arg))


def _owned_result_spellings(overload: FunctionInfo,
                            evidence: 'Sequence[tuple[int, TpyType]]',
                            ) -> 'tuple[bool | None, ...]':
    """Per argument (by its position in `evidence`): for a callable argument
    returning a non-plain `Own[X]` at a callable parameter, whether the
    parameter's declared result writes `Own[T]` (True) or is a bare type
    parameter bound to `Own[X]` (False); None for any other argument."""
    params = overload.root.params
    out: list[bool | None] = []
    for i, arg_t in evidence:
        found: bool | None = None
        declared = (unwrap_readonly(unwrap_ref_type(params[i].type))
                    if i < len(params) else None)
        arg = unwrap_readonly(unwrap_ref_type(arg_t))
        if is_callable_type(declared) and is_callable_type(arg):
            got = unwrap_readonly(arg.return_type)
            ret = unwrap_readonly(unwrap_ref_type(declared.return_type))
            if isinstance(got, OwnType) and not got.is_plain():
                if isinstance(ret, TypeParamRef):
                    found = False
                elif (isinstance(ret, OwnType)
                        and isinstance(ret.wrapped, TypeParamRef)):
                    found = True
        out.append(found)
    return tuple(out)


def _owned_result_tiebreak(tied: list[int],
                           fits: 'Mapping[int, OverloadFit]') -> list[int]:
    """The tied candidates no other one beats on an owned callable result:
    a written `Own[T]` taking an owned result is a more specific fit than a
    bare `T` bound to it -- the bare `T` fallback, one level down inside the
    callable's type. A candidate is beaten only at a position where another
    writes `Own[T]` and it is bare, and nowhere the other way round; two
    that neither write `Own[T]` stay tied."""
    def beats(a: tuple, b: tuple) -> bool:
        pairs = list(zip(a, b))
        return (any(x is True and y is False for x, y in pairs)
                and not any(x is False and y is True for x, y in pairs))
    spell = {i: fits[i].owned_results for i in tied}
    return [i for i in tied
            if not any(beats(spell[j], spell[i]) for j in tied if j != i)]


def _has_type_param_params(overload: FunctionInfo) -> bool:
    """Whether `overload` still names its own type parameters in its
    parameters (a generic not yet instantiated by the call site)."""
    return overload.is_generic() and any(
        contains_type_param(p.type) for p in overload.params)


def _classify_overload(
    overload: FunctionInfo,
    evidence: 'Sequence[tuple[int, TpyType]]',
    ranking: 'CallRanking',
    joined_out: 'IdentityMap[FunctionInfo, dict[str, TpyType]] | None' = None,
    convert: bool = False,
    binding: dict[str, TpyType] | None = None,
    inferred_out: 'IdentityMap[FunctionInfo, dict[str, TpyType]] | None' = None,
) -> OverloadFit | None:
    """Classify every argument against the parameter of ``overload`` it
    binds (`evidence`, `bound_evidence`), returning its fit or ``None`` if
    any arg rejects (or the container arguments do not fit it together).

    Strict (``convert`` off): for a generic overload (``TypeParamRef`` in
    params) inference runs first (validating type-parameter bounds through
    the one bound predicate) and ``_classify_generic_param_match`` gives the
    TPR params their cells; one refused for a joined fixed-int binding
    leaves its bindings in ``joined_out`` for the conversion stage.

    ``convert`` on: an argument the strict match refuses takes a
    ``CONVERTED`` cell where a conversion accepts it (`CallRanking.cell`).
    Parameters are taken as given -- at ``binding``, a joined fixed-int
    binding, when there is one -- with no inference.
    """
    classifier = ranking.classifier
    default_int_type = ranking.default_int_type
    type_ops = ranking.type_ops
    params = overload.params
    if convert and binding is not None:
        assert type_ops is not None
        params = type_ops.substitute_method_type_params(overload, binding).params
    has_tpr = not convert and _has_type_param_params(overload)
    inferred: dict[str, TpyType] | None = None
    if has_tpr:
        if type_ops is None:
            return None
        joined: set[str] = set()
        inferred = type_ops.infer_type_params_for_function(
            overload, [t for _, t in evidence],
            joined=joined, slots=[slot for slot, _ in evidence],
            literal=ranking.literal_type,
        )
        # A joined fixed-int binding converts an argument, so it is no
        # strict match; the conversion stage ranks it at its instantiation.
        if inferred is not None and joined and joined_out is not None:
            joined_out[overload] = inferred
        if inferred is not None and inferred_out is not None:
            # The conversion stage ranks it at its declared parameters, but
            # a winner there is instantiated at what the arguments bound.
            inferred_out[overload] = inferred
        if inferred is None or joined:
            return None
    per_arg: list[tuple[MatchTier, int]] = []
    meets: list[ContainerMeet | None] = []
    narrowing = 0
    conversion_widening = 0
    for i, arg_t in evidence:
        ptype = operand_param_type(params[i])
        resolved = ptype
        if (has_tpr and is_open_container(arg_t)
                and contains_type_param(ptype)):
            resolved = type_ops.substitute_types(ptype, inferred)
        meet = (_undecided_container_arm(arg_t, resolved, type_ops,
                                         call_resolves_param(overload, i))
                if is_open_container(arg_t) else None)
        meets.append(meet)
        # An instantiation a call site substituted before ranking: the
        # declared parameter, not the instantiated one, gives the tier.
        declared = (overload.root.params[i].type
                    if not has_tpr and call_resolves_param(overload, i)
                    else None)
        if meet is not None and not is_protocol_type(
                unwrap_ref_type(unwrap_readonly(resolved))):
            if not meet.accepted:
                return None
            cell = (MatchTier.EXACT_CONCRETE if resolved is ptype
                    else MatchTier.EXACT_GENERIC_SHAPE, 0)
            if declared is not None:
                cell = _declared_tier(declared, cell)
        elif has_tpr and contains_type_param(ptype):
            cell = _classify_generic_param_match(
                ptype, arg_t, inferred, type_ops, classifier, default_int_type,
            )
        else:
            found = ranking.cell(
                arg_t, ptype, convert=convert,
                lends=overload.lends_optional(overload.params[i].name))
            if found is None:
                return None
            cell = (found.tier, found.cost)
            if found.tier is MatchTier.CONVERTED:
                narrowing += found.conversion.narrowing
                conversion_widening += found.conversion.widening
            elif declared is not None:
                cell = _declared_tier(declared, cell)
        # A protocol match that widens the argument's elements converts
        # it: ranked with the container widening, before any tier. An
        # argument with a container meet has its widening counted there.
        if cell[0] in (MatchTier.PROTOCOL_EXPLICIT,
                       MatchTier.GENERIC_PROTOCOL_EXPLICIT):
            if meet is None:
                conversion_widening += cell[1]
            cell = (cell[0], 0)
        per_arg.append(cell)
    widening = _container_fit(meets, default_int_type, type_ops)
    if widening is None:
        return None
    return OverloadFit(widening, narrowing, conversion_widening, tuple(per_arg),
                       _owned_result_spellings(overload, evidence))


class OverloadCandidate(NamedTuple):
    """One candidate of an overloaded call: the signature and the argument
    types the call has at it, as written (a `CallSource` with each
    operand's type in place of its node; a caller that types arguments per
    candidate passes each its own). The ranking places them on the
    signature through the call's one binding: `binding`, where the caller
    bound the call to the candidate already, else bound here."""
    overload: FunctionInfo
    args: CallSource
    binding: 'ArgBinding | None' = None


def typed_source(args: 'CallSource | Sequence[TpyType]') -> CallSource:
    """`args` as a typed `CallSource`: a list is positional types."""
    return args if isinstance(args, CallSource) else CallSource(tuple(args))


class OverloadPick(NamedTuple):
    """`rank_overload_candidates`' answer: the winning candidate's index,
    None when none is applicable, and the candidates the strict stage
    found applicable (empty when it found none)."""
    winner: int | None
    strict: tuple[int, ...] = ()
    # The type arguments a generic winner was ranked at (its own type
    # parameters inferred from the arguments), None for a plain one.
    subst: 'dict[str, TpyType] | None' = None
    # The call's binding to the winner, by which it was ranked.
    binding: 'ArgBinding | None' = None


def _pick_best(candidates: list[OverloadCandidate],
               ranked: list[tuple[tuple, int]], converted: bool,
               fits: 'Mapping[int, OverloadFit]') -> int:
    """The tie rule of every overloaded call: the best-ranked of the
    applicable `(rank, index)` pairs. Candidates of one declaration (its
    `root`: views of it at several substitutions) stand for one; a top tie
    between distinct declarations is refused in either stage
    (`OverloadAmbiguityError`) -- even when their substitutions coincide,
    or declaration order would decide."""
    ranked = sorted(ranked, key=lambda r: r[0])
    best = ranked[0][0]
    seen: set[int] = set()
    tied: list[int] = []
    for score, index in ranked:
        if score != best:
            break
        key = id(candidates[index].overload.root)
        if key not in seen:
            seen.add(key)
            tied.append(index)
    if len(tied) > 1:
        tied = _owned_result_tiebreak(tied, fits)
    if len(tied) > 1:
        raise OverloadAmbiguityError(
            tuple(candidates[i].overload for i in tied), converted)
    return tied[0]


def rank_overload_candidates(
    candidates: list[OverloadCandidate],
    ranking: 'CallRanking',
    readonly_receiver: bool | None = None,
) -> OverloadPick:
    """Two-stage overload resolution over one ranking (`OverloadFit.rank`)
    with ``readonly_receiver`` given for a method call's receiver.

    On a readonly receiver the arguments pick, and the receiver kind only
    breaks a tie (the last rank component): a mutating winner is then
    refused by the receiver's readonly check, as a call to that variant
    alone is, rather than a worse-fitting readonly variant running. On a
    mutable receiver the mutating variants are ranked first, both stages,
    and the readonly ones only when none of them applies. A tie among the
    variants ranked together stays ambiguous."""
    declared = [c.overload.declared_readonly for c in candidates]
    split = readonly_receiver is not None and len(set(declared)) > 1
    if not split:
        return _rank_stages(candidates, ranking)
    if readonly_receiver:
        return _rank_stages(candidates, ranking, readonly_tiebreak=True)
    preferred = [i for i, ro in enumerate(declared) if ro == readonly_receiver]
    others = [i for i, ro in enumerate(declared) if ro != readonly_receiver]
    for part in (preferred, others):
        pick = _rank_stages([candidates[i] for i in part], ranking)
        if pick.winner is not None:
            return OverloadPick(part[pick.winner],
                                tuple(part[i] for i in pick.strict),
                                pick.subst, pick.binding)
    return OverloadPick(None)


def _receiver_ranked(rank: tuple, cand: OverloadCandidate,
                     readonly_tiebreak: bool) -> tuple:
    """`rank`, with a readonly variant ahead in a tie when
    ``readonly_tiebreak``."""
    if not readonly_tiebreak:
        return rank
    return (*rank, not cand.overload.declared_readonly)


def _rank_stages(
    candidates: list[OverloadCandidate],
    ranking: 'CallRanking',
    readonly_tiebreak: bool = False,
) -> OverloadPick:
    """The two stages of `rank_overload_candidates` over one partition;
    with ``readonly_tiebreak``, a readonly variant wins a tie the arguments
    leave.

    The strict stage takes the candidates that convert no argument; then
    the conversion stage ranks every candidate a conversion makes
    applicable, a generic refused for a joined fixed-int binding at its
    instantiation. A candidate the call's arguments do not bind to
    (`bound_evidence`) is not applicable; a non-generic one is classified
    once for both stages. Without ``type_ops`` a generic candidate takes
    part in the conversion stage only, at its declared parameters.
    """
    joined: IdentityMap[FunctionInfo, dict[str, TpyType]] = IdentityMap()
    inferred: IdentityMap[FunctionInfo, dict[str, TpyType]] = IdentityMap()
    fits: list[OverloadFit | None] = []
    evidences: list[list[tuple[int, TpyType]] | None] = []
    bindings: list[ArgBinding | None] = []
    for cand in candidates:
        overload = cand.overload
        bound = (cand.binding if cand.binding is not None
                 else bind(cand.args, overload.params, overload.name))
        generic = _has_type_param_params(overload)
        if isinstance(bound, BindReject):
            evidences.append(None)
            bindings.append(None)
            fits.append(None)
            continue
        evidence = bound.evidence(cand.args)
        # An omitted `typing.overload` copy parameter ranks as the
        # implementation's default written there.
        cells = [(i, t) for i in bound.omitted()
                 if (t := overload.params[i].omitted_arg) is not None]
        if cells:
            evidence = sorted(evidence + cells, key=lambda cell: cell[0])
        evidences.append(evidence)
        bindings.append(bound)
        if generic and ranking.type_ops is None:
            # Nothing to infer with: only the conversion stage takes it, at
            # its parameters as declared.
            fits.append(None)
            continue
        fits.append(_classify_overload(
            overload, evidence, ranking, joined_out=joined,
            convert=not generic, inferred_out=inferred,
        ))
    strict = [i for i, fit in enumerate(fits)
              if fit is not None and fit.converted == 0]
    if strict:
        best = _pick_best(candidates,
                          [(_receiver_ranked(fits[i].rank(), candidates[i],
                                             readonly_tiebreak), i)
                           for i in strict],
                          converted=False,
                          fits={i: fits[i] for i in strict})
        return OverloadPick(best, tuple(strict),
                            inferred.get(candidates[best].overload),
                            bindings[best])
    ranked: list[tuple[tuple, int]] = []
    ranked_fits: dict[int, OverloadFit] = {}
    for index, cand in enumerate(candidates):
        fit = fits[index]
        evidence = evidences[index]
        if evidence is not None and _has_type_param_params(cand.overload):
            fit = _classify_overload(
                cand.overload, evidence, ranking, convert=True,
                binding=joined.get(cand.overload),
            )
        if fit is not None:
            ranked_fits[index] = fit
            ranked.append((_receiver_ranked(fit.rank(), cand, readonly_tiebreak),
                           index))
    if not ranked:
        return OverloadPick(None)
    best = _pick_best(candidates, ranked, converted=True, fits=ranked_fits)
    winner = candidates[best].overload
    return OverloadPick(best, (), joined.get(winner) or inferred.get(winner),
                        bindings[best])


def structural_matches(overloads: list[FunctionInfo], args: CallSource,
                       inherits: Inherits) -> list[FunctionInfo]:
    """The generic overloads whose declared parameters take `args` (types,
    as written) by shape alone, a type parameter matching anything: the
    candidates a call no ranking took names in its diagnostic."""
    out: list[FunctionInfo] = []
    for overload in overloads:
        if not _has_type_param_params(overload):
            continue
        evidence = bound_evidence(overload, args)
        if isinstance(evidence, BindReject):
            continue
        if all(_structural_match(t, operand_param_type(overload.params[i]),
                                 inherits)
               for i, t in evidence):
            out.append(overload)
    return out


def filter_receiver_overloads(
    overloads: list[FunctionInfo],
    is_consuming_receiver: bool | None = None,
) -> list[FunctionInfo]:
    """The variants of a method set a receiver of this kind can call: a
    consuming receiver the consuming ones, a borrowing receiver the others,
    each only when the set has some. None skips the filter. (The readonly
    axis is the ranking's first component, `rank_overload_candidates`.)"""
    if is_consuming_receiver is not None and any(m.is_consuming for m in overloads):
        if is_consuming_receiver:
            consuming = [m for m in overloads if m.is_consuming]
            if consuming:
                overloads = consuming
        else:
            borrowing = [m for m in overloads if not m.is_consuming]
            if borrowing:
                overloads = borrowing
    return overloads


def pins_const_receiver(winner: FunctionInfo,
                        overloads: list[FunctionInfo]) -> bool:
    """Whether a method call passes its receiver const so C++ runs
    `winner`, the variant ranked: a readonly one beside mutating variants
    of the same C++ name, which C++ would prefer for a receiver in mutable
    storage whenever it can convert the arguments. A readonly receiver
    pins too: readonly in TPy is not const C++ storage (an owned
    `readonly[T]` local is a plain `T`); lowering drops the pin where the
    receiver's storage is const (`receiver_storage_const`). A named
    variant shares its C++ name with its clone family only
    (`variant_cpp_name`), a native one with the variants bound to the same
    C++ symbol (`cpp_overload_name`)."""
    name = cpp_overload_name(winner)
    return (winner.emits_const
            and any(not m.emits_const
                    and (name is None or cpp_overload_name(m) in (name, None))
                    for m in overloads))


def cpp_overload_name(fi: FunctionInfo) -> tuple | None:
    """The C++ name a call of `fi` names, which C++ overload resolution
    picks among: its variant name, else the free function or member its
    `@native` binding (or its source name) spells. None for a
    `@cpp_template`, whose text may call anything."""
    if fi.variant_cpp_name is not None:
        return ("member", fi.variant_cpp_name)
    if fi.cpp_template is not None:
        return None
    return ("free" if fi.native_function else "member",
            fi.native_name or fi.name)



class CallRanking(NamedTuple):
    """The checkers every overloaded call -- a method, free function,
    constructor, operator, subscript, `raise`, `__deref__` or `in` -- ranks
    its overload set with, bound once (`call_ranking`), so every call kind
    ranks by one rule and an operator's dunder set is ranked exactly as the
    named call to it is."""
    protocol_checker: ProtocolChecker
    classifier: ProtocolClassifier
    deref_checker: DerefChecker | None
    default_int_type: TpyType | None
    subclass_checker: SubclassChecker
    type_ops: 'TypeOperations | None'
    receives: 'ReceiveChecker'
    # Where a numeric literal argument is at home (`LiteralHomes`); unset,
    # the default int (`default_int_type`) and `float`.
    homes: LiteralHomes = LiteralHomes()
    # The type an int literal with no home there takes (the default int,
    # else `int` beyond it: `SemanticContext.default_int_for_literal`);
    # unset, `default_int_type`.
    literal_default: 'Callable[[TpyType], TpyType] | None' = None

    def literal_type(self, lit: TpyType) -> TpyType:
        """The type an int literal of this call binds a type parameter
        at: its home when the home holds its value (the coercion row's
        range, as an operator literal's home is taken,
        `operators.literal_home`), else `literal_default`."""
        home = self.homes.int_home
        if (home is not None and isinstance(lit, IntLiteralType)
                and not coercion_refuses_value(lit, home, CoercionContext.ARG)):
            return home
        if self.literal_default is not None:
            return self.literal_default(lit)
        assert self.default_int_type is not None
        return self.default_int_type

    def resolve(self, overloads: list[FunctionInfo],
                args: 'CallSource | Sequence[TpyType]',
                is_readonly_receiver: bool | None = None,
                is_consuming_receiver: bool | None = None,
                ) -> FunctionInfo | None:
        """The winner of ``overloads`` at one argument list (``args``, the
        argument types as written: positionals and keywords; a list is
        positionals only), the receiver's consuming kind filtered first
        (`filter_receiver_overloads`); None when none matches. A genuine
        tie at the top raises ``OverloadAmbiguityError`` rather than
        being broken by declaration order. Each candidate takes the
        arguments where the call's binding places them on it, so keywords
        rank as their positional twins do."""
        overloads = filter_receiver_overloads(overloads, is_consuming_receiver)
        pick = self.rank(overloads, args, is_readonly_receiver)
        return overloads[pick.winner] if pick.winner is not None else None

    def rank(self, overloads: list[FunctionInfo],
             args: 'CallSource | Sequence[TpyType]',
             is_readonly_receiver: bool | None = None,
             ) -> OverloadPick:
        """`rank_overload_candidates` over ``overloads`` at one argument
        list: the pick with its stage."""
        args = typed_source(args)
        return rank_overload_candidates(
            [OverloadCandidate(ov, args) for ov in overloads],
            self, readonly_receiver=is_readonly_receiver)

    def at_home(self, built: TpyType) -> 'CallRanking':
        """This ranking at a constructor call of integer type `built`: an
        int literal is at home there (`int8(100)` binds `T = int8`), as an
        operator literal's home is the other operand
        (`operators.literal_home`). A float literal is a `float` at every
        constructor, so `float32(0.1)` converts it as `float32(v)` does."""
        return self._replace(homes=self.homes._replace(int_home=built))

    def admits(self, arg_type: TpyType, param_type: TpyType) -> bool:
        """Whether an argument of `arg_type` may be passed at `param_type`
        (`cell`) -- the per-argument applicability the ranking applies. A
        filter on it never drops a variant the full ranking could pick: a
        parameter naming a type parameter or a container literal's open
        leaf, or an undecided container argument, is taken as admitting."""
        if (contains_type_param(param_type) or contains_pending_leaf(param_type)
                or is_open_container(arg_type)):
            return True
        return self.cell(arg_type, param_type, lends=True) is not None

    def cell(self, arg_type: TpyType, param_type: TpyType, *,
             convert: bool = True, open_leaf: bool | None = None,
             lends: bool = False) -> _Cell | None:
        """The one cell computation of the ranking: an argument's strict
        match at its parameter (`_classify_strict_match`), else -- with
        `convert` -- a conversion, the ranked ones (`_converted_cell`)
        first, then the argument receive's (`received`); None when nothing
        takes it. `open_leaf` is whether the parameter holds a container
        literal's open leaf, when the caller has decided it; `lends`
        whether it takes an Optional class as a borrow
        (`FunctionInfo.lends_optional`)."""
        strict = _classify_strict_match(
            arg_type, param_type, self.classifier, self.default_int_type,
            self.type_ops, self.subclass_checker, self.homes)
        if strict is None and lends:
            # A borrow of an Optional subclass is one of the subclass; an
            # Optional payload (`T | None` at `T = A | None`) is a stored one.
            arg, target = (pointer_repr_optional(t)
                           for t in (drop_own_marker(arg_type), param_type))
            if (arg is not None and target is not None
                    and pointer_repr_optional(target.inner) is None):
                strict = _classify_strict_match(
                    arg.inner, target.inner,
                    subclass_checker=self.subclass_checker)
        if strict is not None:
            return _Cell(strict[0], strict[1], _NO_CONVERSION)
        if not convert:
            return None
        conversion = _converted_cell(
            arg_type, param_type, self.protocol_checker, self.deref_checker,
            self.subclass_checker, self.default_int_type, self.homes,
            self.type_ops.inherits_in_cpp if self.type_ops is not None
            else None)
        if conversion is None:
            conversion = self.received(arg_type, param_type, open_leaf)
        if conversion is None:
            return None
        return _Cell(MatchTier.CONVERTED, conversion.cost, conversion)

    def received(self, arg_type: TpyType, param_type: TpyType,
                 open_leaf: bool | None = None) -> _Conversion | None:
        """How an argument no ranked conversion takes converts where the
        argument receive takes it, None where the receive refuses it. A
        member injected into a union parameter costs its best accepting
        member's own conversion plus one widening -- so an `int` at
        `None | int32 | str` narrows as at `int32` and loses to a variant
        taking `int32` alone; a tuple the sum of its elements'; any other
        conversion a cost of one. A container literal's open leaf is
        decided by the receive, which widens it, so it is taken free.
        Whether the parameter holds one is decided once for the whole
        parameter: none of its parts holds one when it does not."""
        if open_leaf is None:
            open_leaf = contains_pending_leaf(param_type)
        if open_leaf:
            return _NO_CONVERSION
        if not self.receives(arg_type, param_type):
            return None
        return self._receive_price(arg_type, param_type)

    def _receive_price(self, arg_type: TpyType,
                       param_type: TpyType) -> _Conversion:
        """`received`'s price of a conversion the receive takes, at a
        parameter holding no open leaf."""
        arg = _bare_type(arg_type)
        target = _conversion_target(arg, param_type)
        if isinstance(target, UnionType):
            sources = arg.members if isinstance(arg, UnionType) else (arg,)
            prices = [self._member_price(src, target.members)
                      for src in sources]
            return _Conversion(max(c.narrowing for c in prices),
                               max(c.widening for c in prices) + 1,
                               max(c.cost for c in prices))
        if isinstance(target, OptionalType):
            if isinstance(arg, OptionalType):
                return self._element_price(arg.inner, target.inner)
            return _Conversion(0, 1, 0)
        if (isinstance(arg, TupleType) and isinstance(target, TupleType)
                and len(arg.element_types) == len(target.element_types)):
            elems = [self._element_price(a, p) for a, p in
                     zip(arg.element_types, target.element_types)]
            return _Conversion(sum(c.narrowing for c in elems),
                               sum(c.widening for c in elems),
                               sum(c.cost for c in elems))
        return _Conversion(0, 0, 1)

    def _member_price(self, source: TpyType,
                      members: 'tuple[TpyType, ...] | list[TpyType]',
                      ) -> _Conversion:
        """The cheapest conversion of `source` into one of a union's
        `members`."""
        prices = [found.conversion for found in
                  (self.cell(source, member, open_leaf=False)
                   for member in members)
                  if found is not None]
        return min(prices) if prices else _Conversion(0, 0, 1)

    def _element_price(self, arg: TpyType, param: TpyType) -> _Conversion:
        """One element's conversion inside a received tuple or optional."""
        found = self.cell(arg, param, open_leaf=False)
        return (found.conversion if found is not None
                else self._receive_price(arg, param))


def call_ranking(ctx: 'SemanticContext', protocols: 'ProtocolCheckerObj',
                 type_ops: 'TypeOperations',
                 compat: 'TypeCompatibility') -> CallRanking:
    """The checkers of an overloaded call's ranking, bound."""
    def receives(arg_type: TpyType, param_type: TpyType) -> bool:
        return compat.is_type_compatible(arg_type, param_type,
                                         CoercionContext.ARG)
    return CallRanking(
        protocol_checker=protocols.type_conforms_to_protocol,
        classifier=protocols.classify_protocol_conformance,
        deref_checker=type_ops.get_deref_coercion_target,
        default_int_type=ctx.default_int_type,
        subclass_checker=ctx.registry.subclass_distance,
        type_ops=type_ops,
        receives=receives,
        literal_default=ctx.default_int_for_literal,
    )
