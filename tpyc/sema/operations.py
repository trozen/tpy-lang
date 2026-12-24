"""Which function each comparison, membership test and loop runs.

The walk registers an operation while its operands' scope is open
(`SemanticContext.register_operation`); `OperationRecorder.write_records`
decides its record once the body has settled, over the operand types the
settle left. A reader takes the record (`SemanticContext.operation`,
`SemanticContext.loop`) and derives nothing itself.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..typesys import (
    AliasRef, AnyType, CompareHow, Comparison, FLOAT, FloatLiteralType,
    IntLiteralType, LoopSteps, OptionalType, RecursiveAliasInstanceType,
    TpyType, TupleType, TypeParamRef, answers_as_call, is_any_float_type,
    is_any_int_type, is_dyn_protocol, is_protocol_type, same_class,
    unwrap_qualifiers, view_family_of,
)
from ..modules.defs import BINOP_TO_METHOD, COMPARE_TO_REFLECTED_METHOD
from ..parse import (TpyComprehensionGenerator, TpyExpr, TpyForEach,
                     TpyTupleLiteral)
from ..type_def_registry import (float_traits_of, is_bool_type, is_enum_type,
                                 is_int_enum_type, is_set)
from .context import Operand, PendingLoop, loop_key
from .iter_loans import loop_steps
from .landings import union_members
from .literal_utils import is_char_literal_init
from .list_literals import IterableHelper

if TYPE_CHECKING:
    from ..typesys import ResolvedBinop
    from .context import PendingOperation, SemanticContext
    from .operators import OperatorResolver

MEMBERSHIP_OPS = frozenset(("in", "not in"))
IDENTITY_OPS = frozenset(("is", "is not"))
# An identity test over enum members or a bool literal becomes `==`
# (`ExpressionAnalyzer._analyze_binop_in`); one that stays has no record.
RECORDED_OPS = MEMBERSHIP_OPS | IDENTITY_OPS | frozenset(
    ("==", "!=", "<", "<=", ">", ">="))


class OperationRecorder:
    """Decides the records of the operations a body registered."""

    def __init__(self, ctx: SemanticContext,
                 operators: OperatorResolver) -> None:
        self.ctx = ctx
        self.operators = operators

    def write_records(self) -> None:
        """Write the record of every operation of the settled body. It reads
        facts only: a diagnostic, a move or a copy decided here would come
        after everything that reads them."""
        fs = self.ctx.func
        pending, fs.pending_operations = fs.pending_operations, []
        for op in pending:
            node = op.node
            if isinstance(op, PendingLoop):
                steps = self._loop(node, op.source)
                if steps is not None:
                    self.ctx.operations[loop_key(node)] = steps
                continue
            if node.op in IDENTITY_OPS:
                continue
            self.ctx.operations[node] = (
                self._membership(op) if node.op in MEMBERSHIP_OPS
                else self.comparison(
                    node.op, _char_beside(op.left, node.left, op.right.type),
                    _char_beside(op.right, node.right, op.left.type)))

    def _loop(self, node: TpyForEach | TpyComprehensionGenerator,
              source: Operand) -> LoopSteps | None:
        return loop_steps(
            self.ctx, source.type, source.readonly,
            is_async=isinstance(node, TpyForEach) and node.is_async,
            consuming=node.consuming_iter_fi)

    def comparison(self, op: str, left: Operand, right: Operand, *,
                   part: bool = False) -> Comparison:
        """What `left op right` runs. A `part` compares two values inside a
        container's or union's comparison, where Python answers an `==` no
        method takes by identity; as an operator of its own the lowering
        refuses it (NO_RULE)."""
        lt, rt = unwrap_qualifiers(left.type), unwrap_qualifiers(right.type)
        left, right = left._replace(type=lt), right._replace(type=rt)
        equality = op in ("==", "!=")
        if isinstance(lt, OptionalType) or isinstance(rt, OptionalType):
            payload = self.comparison(
                op, _payload(left), _payload(right), part=part)
            return (Comparison(CompareHow.OPTIONAL, parts=(payload,))
                    if equality else payload)
        if is_enum_type(lt) and is_enum_type(rt) and not is_int_enum_type(lt):
            return (self._identity(op) if equality
                    else Comparison(CompareHow.NO_RULE))
        if isinstance(lt, TupleType) and isinstance(rt, TupleType):
            return self._tuple(op, lt, rt)
        if not equality and is_set(lt) and is_set(rt):
            return Comparison(CompareHow.SUBSET)
        if part and any(isinstance(t, (AliasRef, RecursiveAliasInstanceType))
                        for t in (lt, rt)):
            # A recursive alias inside itself: its parts are the enclosing
            # union's again, without end.
            return Comparison(CompareHow.UNION)
        lms, rms = union_members(lt), union_members(rt)
        if lms is not None or rms is not None:
            return Comparison(CompareHow.UNION, parts=tuple(
                self.comparison(op, left._replace(type=a),
                                right._replace(type=b), part=True)
                for a in lms or (lt,) for b in rms or (rt,)))
        if any(self._per_instantiation(t) for t in (lt, rt)) or equality and (
                isinstance(lt, AnyType) or isinstance(rt, AnyType)):
            return Comparison(CompareHow.BY_VALUE)
        pick = self.operators.recorded_binop(left, op, right)
        if is_number(lt) and is_number(rt) and (
                pick is None or not (_holds_literal(lt, rt)
                                     and _holds_literal(rt, lt))):
            return Comparison(CompareHow.NUMBERS)
        if pick is not None:
            first = self._method(op, pick)
            if pick.is_reverse and self.operators.right_is_subclass(
                    lt, op, rt):
                other = self._left_method(left, op, right)
                if other is not None:
                    first = replace(first, left_first=self._method(op, other))
            return first
        if self._compares_text(lt, op, rt):
            return Comparison(CompareHow.TEXT)
        if part and equality:
            return self._identity(op)
        return Comparison(CompareHow.NO_RULE)

    def _left_method(self, left: Operand, op: str,
                     right: Operand) -> ResolvedBinop | None:
        """The left operand's own method for `left op right`, `right` of a
        subclass: an instance of the left's class, whatever its C++ type."""
        for asked in (right, right._replace(type=left.type)):
            pick = self.operators.recorded_binop(left, op, asked,
                                                 subclass_first=False)
            if pick is not None and not pick.is_reverse:
                return pick
        return None

    def _compares_text(self, lt: TpyType, op: str, rt: TpyType) -> bool:
        """Whether two of the str or the bytes family compare by the methods
        of `str`, `bytes` or `bytearray`: no class deriving from one writes
        its own where Python may ask it. That is the left operand's, and the
        right one's where its class is a subclass or the two builtins
        differ."""
        left = self._text_class(lt, BINOP_TO_METHOD[op])
        right = self._text_class(rt)
        if left is None or right is None or (
                view_family_of(left) is not view_family_of(right)):
            return False
        return (same_class(left, right)
                and not self.operators.right_is_subclass(lt, op, rt)
                or self._text_class(
                    rt, COMPARE_TO_REFLECTED_METHOD[op]) is not None)

    def _text_class(self, t: TpyType, name: str = "") -> TpyType | None:
        """The `str`, `bytes` or `bytearray` that `t` is or derives from;
        None where a class on the way writes its own `name`."""
        t = self.operators.get_effective_type_for_binop(t)
        record = self.ctx.registry.get_record_for_type(t)
        if record is None:
            return None
        for c, own in ((t, record),
                       *self.ctx.registry.iter_mro_entries(record)):
            if view_family_of(c) is not None:
                return self.operators.python_class(c)
            if name in own.methods:
                return None
        return None

    @staticmethod
    def _method(op: str, pick: ResolvedBinop) -> Comparison:
        return Comparison(CompareHow.METHOD, call=pick, negated=(
            op == "!=" and pick.method.name == "__eq__"))

    @staticmethod
    def _identity(op: str) -> Comparison:
        return Comparison(CompareHow.SAME_OBJECT, negated=op == "!=")

    @staticmethod
    def _per_instantiation(t: TpyType) -> bool:
        """A type parameter's value, or a static protocol's: C++ compares it
        at the concrete type of each instantiation."""
        return isinstance(t, TypeParamRef) or (
            is_protocol_type(t) and not is_dyn_protocol(t))

    def _tuple(self, op: str, left: TupleType, right: TupleType) -> Comparison:
        """Element by element: `==` finds the first pair that differs, which
        an ordering then orders."""
        pairs = [(Operand(a), Operand(b)) for a, b in
                 zip(left.element_types, right.element_types)]
        parts = tuple(self.comparison("==", a, b, part=True) for a, b in pairs)
        if op in ("==", "!="):
            return Comparison(CompareHow.ELEMENTS, parts=parts,
                              negated=op == "!=")
        if any(answers_as_call(a.type) and p.how is CompareHow.SAME_OBJECT
               for (a, _), p in zip(pairs, parts)):
            # The runtime orders such elements both ways instead of
            # comparing their addresses.
            parts = ()
        return Comparison(
            CompareHow.ELEMENTS, parts=parts,
            order_parts=tuple(self.comparison(op, a, b, part=True)
                              for a, b in pairs))

    def _membership(self, op: PendingOperation) -> Comparison:
        """What `needle in haystack` runs. A comparison of its parts has the
        element on the left and the needle on the right."""
        node, needle = op.node, op.left
        haystack = unwrap_qualifiers(op.right.type)
        negated = node.op == "not in"
        record = self.ctx.registry.get_record_for_type(haystack)
        if record is not None and record.is_typed_dict:
            return Comparison(CompareHow.FIELD, negated=negated)
        if record is not None and self.operators.dunder_overloads(
                record, "__contains__"):
            call = self.operators.recorded_membership(
                op.right._replace(type=haystack), needle)
            return (Comparison(CompareHow.METHOD, call=call, negated=negated)
                    if call is not None else Comparison(CompareHow.NO_RULE))
        if isinstance(haystack, TupleType) and isinstance(node.right,
                                                          TpyTupleLiteral):
            return Comparison(CompareHow.ELEMENTS, negated=negated, parts=tuple(
                self.comparison("==", _char_beside(Operand(t), e, needle.type),
                                _char_beside(needle, node.left, t),
                                part=True)
                for t, e in zip(haystack.element_types,
                                node.right.elements)))
        elem = IterableHelper(self.ctx).get_iterable_element_type_or_none(
            haystack)
        if elem is None:
            return Comparison(CompareHow.NO_RULE)
        return Comparison(CompareHow.ITERATE, negated=negated, parts=(
            self.comparison("==", Operand(elem),
                            _char_beside(needle, node.left, elem),
                            part=True),),
            steps=loop_steps(self.ctx, haystack, op.right.readonly))


def _payload(o: Operand) -> Operand:
    return (o._replace(type=o.type.inner) if isinstance(o.type, OptionalType)
            else o)


def _char_beside(o: Operand, expr: TpyExpr, other: TpyType) -> Operand:
    """Operand `o`, spelled `expr`, beside one of type `other`: a
    one-character literal beside a char is a char."""
    other = unwrap_qualifiers(other)
    if isinstance(other, OptionalType):
        other = unwrap_qualifiers(other.inner)
    return (o._replace(type=other) if is_char_literal_init(
        other, unwrap_qualifiers(o.type), expr) else o)


def is_number(t: TpyType) -> bool:
    return (is_any_int_type(t) or is_any_float_type(t) or is_bool_type(t)
            or is_int_enum_type(t))


def _holds_literal(t: TpyType, other: TpyType) -> bool:
    """Whether a method of `t`'s type compares number literal `other` at its
    own value: a float32 does not hold 0.1, nor any float every integer."""
    traits = float_traits_of(FLOAT if isinstance(t, FloatLiteralType) else t)
    return (traits is None
            or not isinstance(other, (IntLiteralType, FloatLiteralType))
            or other.value is None
            or traits.rounded(other.value) == other.value)
