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
    AliasRef, AnyType, CompareHow, Comparison, ElementEffect, IntLiteralType,
    LoopSteps, OptionalType, PendingContainerType, ReadonlyType,
    RecursiveAliasInstanceType, TpyType, TupleType, TypeParamRef,
    answers_as_call, is_dyn_protocol, is_number_literal, is_protocol_type,
    resolve_int_literals, same_class, unwrap_qualifiers, view_family_of,
)
from ..modules.defs import BINOP_TO_METHOD, COMPARE_TO_REFLECTED_METHOD
from ..parse import (TpyArrayLiteral, TpyBinOp, TpyComprehensionGenerator,
                     TpyDictLiteral, TpyExpr, TpyForEach, TpyIfExpr,
                     TpyMethodCall, TpyName, TpySetLiteral, TpySubscript,
                     TpyTupleLiteral)
from ..qnames import LIST
from ..type_def_registry import (is_big_int_type, is_bool_type, is_enum_type,
                                 is_int_enum_type, is_set)
from ..value_category import peel_coerce
from .context import Operand, PendingLoop, loop_key
from .iter_loans import loop_steps
from .landings import union_members
from .literal_utils import is_char_literal_init
from .list_literals import IterableHelper
from .number_compare import (Refusal, are_numbers, bool_beside_float,
                             comparison_type, enum_beside_number, is_number_type,
                             payload)

if TYPE_CHECKING:
    from ..typesys import RecordInfo, ResolvedBinop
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
        # The number pairs the comparison being decided cannot compare
        # exactly; None inside a union, whose members the runtime compares.
        self._refused: list[Refusal] | None = []

    def write_records(self) -> list[tuple[TpyBinOp, Refusal]]:
        """Write the record of every operation of the settled body, and
        return the comparisons of two numbers that are refused. It
        reads facts only: a diagnostic, a move or a copy decided here would
        come after everything that reads them."""
        refused = []
        fs = self.ctx.func
        pending, fs.pending_operations = fs.pending_operations, []
        for op in pending:
            node = op.node
            if isinstance(op, PendingLoop):
                steps = self._loop(node, op.source)
                if steps is not None:
                    self.ctx.operations[loop_key(node)] = steps
                continue
            op = op._replace(
                left=op.left._replace(
                    type=self._read(node.left, op.left.type)),
                right=op.right._replace(
                    type=self._read(node.right, op.right.type)))
            if node.op in IDENTITY_OPS:
                continue
            self.ctx.operations[node] = (
                self._membership(op) if node.op in MEMBERSHIP_OPS
                else self.comparison(
                    node.op, _char_beside(op.left, node.left, op.right.type),
                    _char_beside(op.right, node.right, op.left.type)))
            refused += [(node, r._replace(of_several=len(self._refused) > 1))
                        for r in self._refused[:1]]
            self._refused = []
        return refused

    def _read(self, e: TpyExpr, t: TpyType) -> TpyType:
        """The type `t` of operand `e`, where only what reads no name is a
        constant: `i` of `for i in [1, -1]` has the first element's type, a
        constant's or a tuple of them, for as long as its loop is
        analyzed."""
        if isinstance(e, TpyTupleLiteral) and isinstance(t, TupleType):
            return TupleType(tuple(map(self._read, e.elements,
                                       t.element_types)))
        if not (is_number_literal(t) or isinstance(payload(t), TupleType)
                ) or not _reads_name(e):
            return t
        return resolve_int_literals(t, self.ctx.default_int_for_literal)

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
            start = len(self._refused or ())
            inner = self.comparison(
                op, left._replace(type=payload(lt)),
                right._replace(type=payload(rt)), part=part)
            if any(isinstance(t, OptionalType)
                   and enum_beside_number(payload(t), payload(other))
                   for t, other in ((lt, rt), (rt, lt))):
                inner = self._refuse(lt, rt, enum=True)
            if self._refused is not None:
                # A tuple's names its elements already.
                self._refused[start:] = [
                    r if r.element is not None
                    else r._replace(left=lt, right=rt)
                    for r in self._refused[start:]]
            return (Comparison(CompareHow.OPTIONAL, parts=(inner,))
                    if equality else inner)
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
            outside, self._refused = self._refused, None
            parts = tuple(self.comparison(op, left._replace(type=a),
                                          right._replace(type=b), part=True)
                          for a in lms or (lt,) for b in rms or (rt,))
            self._refused = outside
            return Comparison(CompareHow.UNION, parts=parts)
        if any(self._per_instantiation(t) for t in (lt, rt)) or equality and (
                isinstance(lt, AnyType) or isinstance(rt, AnyType)):
            return Comparison(CompareHow.BY_VALUE)
        if is_number_type(lt) and is_number_type(rt):
            both = comparison_type(lt, rt)
            enum = part and (enum_beside_number(lt, rt)
                             or enum_beside_number(rt, lt))
            if self._refused is None:
                # A union's: a method only where one side's type is the one
                # compared in, as the runtime converts neither.
                if both not in (lt, rt):
                    return Comparison(CompareHow.NUMBERS)
            elif enum or both is None:
                return self._refuse(lt, rt, enum=enum)
            elif not (isinstance(lt, IntLiteralType)
                      and isinstance(rt, IntLiteralType)):
                # Two whole constants stay at the width a variable set to
                # them has (`(c := 2) > 0`).
                left = right = Operand(both)
        pick = self.operators.recorded_binop(left, op, right)
        if pick is None and is_number_type(lt) and is_number_type(rt):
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

    def _refuse(self, left: TpyType, right: TpyType,
                **why: bool) -> Comparison:
        if self._refused is not None:
            self._refused.append(Refusal(left, right, **why))
        return Comparison(CompareHow.NUMBERS)

    def _restate(self, start: int, **changes: object) -> None:
        """Say of the refusals from `start` on where they stand."""
        if self._refused is not None:
            self._refused[start:] = [r._replace(**changes)
                                     for r in self._refused[start:]]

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
        parts = []
        for i, (a, b) in enumerate(pairs):
            start = len(self._refused or ())
            parts.append(self.comparison("==", a, b, part=True))
            self._restate(start, element=i)
        parts = tuple(parts)
        if op in ("==", "!="):
            return Comparison(CompareHow.ELEMENTS, parts=parts,
                              negated=op == "!=")
        if any(answers_as_call(a.type) and p.how is CompareHow.SAME_OBJECT
               for (a, _), p in zip(pairs, parts)):
            # The runtime orders such elements both ways instead of
            # comparing their addresses.
            parts = ()
        order_parts = []
        for i, (a, b) in enumerate(pairs):
            start = len(self._refused or ())
            order_parts.append(
                self._refuse(a.type, b.type, nan_order=True)
                if bool_beside_float(a.type, b.type)
                else self.comparison(op, a, b, part=True))
            self._restate(start, element=i)
        return Comparison(CompareHow.ELEMENTS, parts=parts,
                          order_parts=tuple(order_parts))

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
            if call is None:
                return Comparison(CompareHow.NO_RULE)
            if call.method.native_element_effect is ElementEffect.LOOKUP:
                call = self._judge_lookup(op, haystack, record, call)
            return Comparison(CompareHow.METHOD, call=call, negated=negated)
        if isinstance(haystack, TupleType) and isinstance(node.right,
                                                          TpyTupleLiteral):
            parts = []
            for t, e in zip(haystack.element_types, node.right.elements):
                start = len(self._refused or ())
                parts.append(
                    self._refuse(t, needle.type, list_bit=True)
                    if self._bit_beside_int(e, t, node.left, needle.type)
                    else self.comparison(
                        "==", _char_beside(Operand(t), e, needle.type),
                        _char_beside(needle, node.left, t), part=True))
                self._restate(start, left_written=not self._loses_cast(e),
                              right_written=not self._loses_cast(node.left))
            return Comparison(CompareHow.ELEMENTS, negated=negated,
                              parts=tuple(parts))
        elem = self._element_type(haystack)
        if elem is None:
            return Comparison(CompareHow.NO_RULE)
        part = self.comparison("==", Operand(elem),
                               _char_beside(needle, node.left, elem),
                               part=True)
        self._refused = [r._replace(left=r.right, right=r.left, among=True,
                                    right_written=False)
                         for r in self._refused]
        return Comparison(CompareHow.ITERATE, negated=negated, parts=(part,),
                          steps=loop_steps(self.ctx, haystack,
                                           op.right.readonly))

    def _loses_cast(self, e: TpyExpr) -> bool:
        """Whether a cast written around `e` in a lookup in a tuple literal
        would be dropped: `e` reads a name that has a constant's type
        (BUGS.md#tuple-literal-needle-constant-cast-dropped)."""
        t = self.ctx.get_expr_type(e)
        return t is not None and is_number_literal(t) and _reads_name(e)

    def _bit_beside_int(self, a: TpyExpr, at: TpyType,
                        b: TpyExpr, bt: TpyType) -> bool:
        """Whether one of `a` and `b` is an element of a `list[bool]` and the
        other an `int` (`Refusal.list_bit`)."""
        at, bt = unwrap_qualifiers(at), unwrap_qualifiers(bt)
        return (is_big_int_type(bt) and is_bool_type(at) and self._list_bit(a)
                or is_big_int_type(at) and is_bool_type(bt)
                and self._list_bit(b))

    def _list_bit(self, e: TpyExpr) -> bool:
        """Whether bool `e` reads an element of a list: a readonly one hands
        out a plain bool, as an Array does."""
        e = peel_coerce(e)
        if isinstance(e, TpyIfExpr):
            return self._list_bit(e.then_expr) and self._list_bit(e.else_expr)
        if not (isinstance(e, TpySubscript) or isinstance(e, TpyMethodCall)
                and e.method == "__getitem__"):
            return False
        t = self.ctx.get_expr_type(e.obj)
        if isinstance(t, PendingContainerType):
            t = self.ctx.container_record(t.literal_id).resolved_type
        if t is None or isinstance(t, ReadonlyType):
            return False
        record = self.ctx.registry.get_record_for_type(unwrap_qualifiers(t))
        registry = self.ctx.registry
        return record is not None and registry.method_owner(
            record, "__getitem__") is registry.get_builtin_record(LIST)

    def _element_type(self, haystack: TpyType) -> TpyType | None:
        return IterableHelper(self.ctx).get_iterable_element_type_or_none(
            haystack)

    def _judge_lookup(self, op: PendingOperation, haystack: TpyType,
                      record: RecordInfo, call: ResolvedBinop) -> ResolvedBinop:
        """Refuse a needle that no element compares with exactly. The call
        with its parameter at the type the needle enters at: the one
        declared, or for a set of int32 and an int64 needle the needle's, as
        the lookup compares by value."""
        elem = self._element_type(haystack)
        needle = unwrap_qualifiers(op.left.type)
        if elem is None or not call.method.params or not (
                are_numbers(needle, elem)
                or isinstance(payload(needle), TupleType)
                and isinstance(payload(elem), TupleType)):
            return call
        taken = unwrap_qualifiers(call.method.params[0].type)
        # The parameter of a set or a dict is the type of its keys, the first
        # one of the class that declares the method, whatever a subclass
        # names; a constant there is converted to it, as a store's is.
        named = unwrap_qualifiers(call.method.root.params[0].type)
        owner = self.ctx.registry.method_owner(record, "__contains__")
        key = (isinstance(named, TypeParamRef)
               and owner.type_params[:1] == [named.name])
        entering = _stored_as(needle, elem) if key else needle
        right = op.node.right
        written = (right.keys if isinstance(right, TpyDictLiteral)
                   else right.elements if isinstance(
                       right, (TpyArrayLiteral, TpySetLiteral)) else ())
        for t in [self._written(e, elem) for e in written] or [elem]:
            self.comparison("==", Operand(entering), Operand(t), part=True)
        self._restate(0, right_written=False, among=not written,
                      key=taken if taken == elem else None)
        if entering is needle and is_number_type(needle) and are_numbers(
                needle, taken):
            to = comparison_type(payload(taken), needle)
            if to is None and not is_number_literal(needle):
                # `u in {1, 2}`: the constants take the needle's type, the
                # set's own does not have every value of it.
                to = needle
            if to not in (None, payload(taken)):
                method = call.method
                return replace(call, method=replace(
                    method, canonical_fi=method.root, params=[
                        replace(method.params[0], type=to),
                        *method.params[1:]]))
        return call

    def _written(self, e: TpyExpr, elem: TpyType) -> TpyType:
        """The type of element `e` of a literal, whose elements are `elem`:
        a constant's keeps its value."""
        value = payload(elem)
        if isinstance(e, TpyTupleLiteral) and isinstance(value, TupleType):
            return TupleType(tuple(map(self._written, e.elements,
                                       value.element_types)))
        t = self.ctx.get_expr_type(e)
        return (self._read(e, t) if t is not None and is_number_literal(t)
                else elem)


def _reads_name(e: TpyExpr) -> bool:
    return isinstance(e, TpyName) or any(map(_reads_name, e.children()))


def _stored_as(needle: TpyType, elem: TpyType) -> TpyType:
    """What key `needle` is compared as with keys of type `elem`."""
    key = payload(elem)
    if isinstance(needle, TupleType) and isinstance(key, TupleType):
        return TupleType(tuple(map(_stored_as, needle.element_types,
                                   key.element_types)))
    return elem if is_number_literal(needle) else needle


def _char_beside(o: Operand, expr: TpyExpr, other: TpyType) -> Operand:
    """Operand `o`, spelled `expr`, beside one of type `other`: a
    one-character literal beside a char is a char."""
    other = payload(other)
    return (o._replace(type=other) if is_char_literal_init(
        other, unwrap_qualifiers(o.type), expr) else o)
