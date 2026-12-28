"""The harness check of the operation records against what the lowering
decided for itself. It goes when the lowering reads the records.

An operation and what it lowered to meet by location and operator. Where the
lowered node names the method it calls, that is the record's: the overload,
its receiver's class, the operand it is called on and whether the answer is
negated ("compared"). A node that names none -- a C++ operator, an element's
or a member's comparison, a loop, which steps what the runtime finds -- says
only its operator, its types and its shape ("operator only").

Not compared: which methods the elements of a tuple and the members of a
union run, how a plain `for` or a comprehension steps its source, and a
method that is `_hidden_from_operators` where the lowering, which knows none, picks
another. The unit tests of the records cover those
(tpyc/sema/test_operation_records.py)."""

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import fields

from tpyc.compiler import CompiledModule
from tpyc.identity_map import IdentityMap
from tpyc.modules.defs import BINOP_TO_METHOD, COMPARE_TO_REFLECTED_METHOD
from tpyc.parse import (TpyComprehensionGenerator, TpyForEach, TpyFunction,
                        TpyName, TpyReturn)
from tpyc.parse.nodes import walk_body_stmts
from tpyc.sema.context import SemanticContext
from tpyc.sema.landings import union_members
from tpyc.sema.list_literals import IterableHelper
from tpyc.sema.number_compare import (comparison_type, is_number_type,
                                      own_number_type)
from tpyc.sema.operations import IDENTITY_OPS
from tpyc.thir.module import LoweredModule
from tpyc.thir.nodes import (
    THIRBinOp, THIRCall, THIRCoerce, THIRConsumingIter, THIRExpr, THIRForEach,
    THIRForIterProto, THIRLiteral, THIRMembership, THIRMethodCall, THIRName,
    THIRStrMembership, THIRTupleMembership, THIRUnaryNot, THIRWalrus)
from tpyc.type_def_registry import (
    enum_info_of, float_traits_of, int_traits_of, is_big_int_type,
    is_int_enum_type, is_set)
from tpyc.typesys import (
    FLOAT, CompareHow, Comparison, FloatLiteralType, IntLiteralType,
    LiteralType, LoopHow, LoopSteps, NominalType, OptionalType, ResolvedBinop,
    TpyType, TupleType, call_spelling, is_number_literal, resolve_int_literals,
    unwrap_qualifiers,
    view_family_of)

COMPARISONS = frozenset(("==", "!=", "<", "<=", ">", ">="))

# What the lowering renders otherwise than its record says, and what a record
# says otherwise than Python: each a filed defect, shown by one case. There an
# exception nothing used fails, so that a fix deletes its line.
EXCEPTIONS_CASE = "operators/records_beside_lowering"
EXCEPTIONS = {
    "frame skips a self-iterator's __iter__":
        "BUGS.md#frame-for-skips-self-iterator-iter",
    "synthesized __iter__": "BUGS.md#synthesized-iter-shadows-base-iter",
    "__iter__ returns another of its class": "BUGS.md#frame-stored-iter-copied",
    "!= runs its own __eq__": "BUGS.md#subclass-ne-runs-own-eq",
    "inherits a builtin's method": "BUGS.md#builtin-subclass-ordering-refused",
    # The lowering always asks the left operand first.
    "subclass first": "BUGS.md#compare-subclass-reflected-priority",
    "union on the left": "BUGS.md#union-left-operand-reflected-compare",
}
(_SELF_ITER, _SYNTHESIZED_ITER, _OTHER_OF_CLASS, _OWN_EQ,
 _HIDDEN, _SUBCLASS_FIRST, _UNION_LEFT) = EXCEPTIONS


class _Check:
    """One module's comparison; `problems`, `used` and `tally` add up over
    the modules of a program."""

    def __init__(self, mod: CompiledModule, lowered: LoweredModule,
                 problems: list[str], used: set[str],
                 tally: Counter[str]) -> None:
        self.mod = mod
        self.ctx: SemanticContext = mod.analyzer.ctx
        self.lowered = lowered
        self.problems = problems
        self.used = used
        self.tally = tally

    def run(self) -> None:
        records: dict[tuple, list[Comparison]] = defaultdict(list)
        loops: dict[object, list[bool]] = defaultdict(list)
        for node, record in self.ctx.operations.items():
            if isinstance(record, LoopSteps):
                # An `own_iter(x)` takes `x` over, not its loop: the lowering
                # writes both the same.
                if getattr(node.iterable, "consuming_iter_fi", None) is None:
                    loops[_at(node.iterable.loc)].append(record.consumes)
                self._loop_names_what_runs(node, record)
            elif node.op not in IDENTITY_OPS:
                records[(_at(node.loc), node.op)].append(record)
        met: set[tuple] = set()
        # The calls under a `not`, which a `not in` may lower to.
        negated: set[int] = set()
        for node in _nodes(self.lowered):
            if isinstance(node, (THIRForEach, THIRForIterProto)):
                self._loop(node, loops)
                continue
            if isinstance(node, THIRUnaryNot):
                negated.add(id(node.operand))
            self._compares_exactly(node)
            op = _operator(node, id(node) in negated)
            if op is None:
                continue
            if op == "not in" and (_at(node.loc), op) not in records:
                op = "in"  # `not (x in b)`
            key = (_at(node.loc), op)
            found = records.get(key)
            if found is not None and node.loc is not None:
                met.add(key)
                self._operation(node, op, found)
            elif not isinstance(node, (THIRCall, THIRMethodCall)):
                self._unrecorded(node.loc)
        for frame in self.lowered.thir_resumable_frames.values():
            self._frame_loops(frame)
        self.tally["not matched"] += sum(
            len(r) for key, r in records.items() if key not in met)

    def _unrecorded(self, loc: object) -> None:
        self.tally["no location" if loc is None else "unrecorded"] += 1

    def _wrong(self, loc: object, op: str, rendered: str,
               records: Iterable[object]) -> None:
        line = getattr(loc, "line", "?")
        said = " or ".join(sorted({_show(r) for r in records}))
        self.problems.append(f"{self.mod.name}:{line}: '{op}': the record "
                             f"says {said}; the lowering {rendered}")

    # -- comparisons and membership tests

    def _operation(self, node: THIRExpr, op: str,
                   records: list[Comparison]) -> None:
        agrees = (self._membership_agrees
                  if op in ("in", "not in") else self._comparison_agrees)
        if any(_negates(op, r) == r.negated and agrees(node, r)
               for r in records):
            self.tally["compared" if _names_method(node)
                       else "operator only"] += 1
            return
        excused = {self._excuse(node, op, r) for r in records} - {None}
        if excused:
            self.used |= excused
            return
        left, right = self._operands(node)
        self._wrong(node.loc, op, f"{_rendered(node)} at {left} and {right}",
                    records)

    def _compares_exactly(self, node: THIRExpr) -> None:
        """Whether C++ compares the numbers `node` lowered to as they are,
        judged by their types alone, the record and the rule it follows
        aside."""
        if isinstance(node, THIRTupleMembership):
            pairs = [(node.left, e) for e in node.elements]
            bare = True
        elif isinstance(node, THIRBinOp) and node.op in COMPARISONS:
            pairs = [(node.left, node.right)]
            bare = "::std::cmp_" not in (node.template_override or "")
        else:
            return
        for pair in pairs:
            a, b = map(self._operand, pair)
            for t, other in ((a, b), (b, a)):
                wrong = _rounds(t, other) or bare and _wraps(t, other)
                if wrong:
                    self.problems.append(
                        f"{self.mod.name}:{getattr(node.loc, 'line', '?')}: "
                        f"C++ {wrong} the {t} it compares with {other}")

    def _comparison_agrees(self, node: THIRBinOp, r: Comparison) -> bool:
        lt, rt = self._operands(node)
        if r.how is CompareHow.OPTIONAL:
            if len(r.parts) != 1:
                return False
            (payload,) = r.parts
            return (payload.negated == _negates(node.op, payload)
                    and self._comparison_agrees(node, payload))
        template = node.template_override or ""
        if (r.how is CompareHow.METHOD and is_number_type(lt)
                and is_number_type(rt)):
            return _compares_numbers(node, r.call, lt, rt)
        if "::tpy::tuple_" in template:
            return (r.how is CompareHow.ELEMENTS and _has_parts(r, lt)
                    and not self._parts_ask_right_first(r))
        if template:
            return r.how in (CompareHow.UNION, CompareHow.BY_VALUE)
        if r.how is CompareHow.METHOD:
            return self._same_pick(node, r.call, lt, rt)
        if r.how is CompareHow.TEXT:
            family = view_family_of(lt)
            return family is not None and family is view_family_of(rt)
        if r.how is CompareHow.SUBSET:
            return is_set(lt) and is_set(rt)
        if r.how is CompareHow.UNION and node.resolved is not None:
            # One method whose parameter is a union.
            pick = node.resolved
            return bool(r.parts) and all(
                p.how is CompareHow.METHOD and (
                    p.call.method.name, p.call.is_reverse) == (
                    pick.method.name, pick.is_reverse) for p in r.parts)
        if r.how in (CompareHow.ELEMENTS, CompareHow.UNION,
                     CompareHow.BY_VALUE):
            return (node.resolved is None
                    and isinstance(lt, TupleType) == (
                        r.how is CompareHow.ELEMENTS)
                    and _has_parts(r, lt, rt)
                    and not self._parts_ask_right_first(r))
        return r.how is CompareHow.SAME_OBJECT and node.resolved is None

    def _same_pick(self, node: THIRBinOp, call: ResolvedBinop, lt: TpyType,
                   rt: TpyType) -> bool:
        """The lowering's pick is older than the settled types, so its
        receiver may be a list where the local became an Array: the record's
        is compared with what the operand lowered at."""
        picked = node.resolved
        if picked is not None:
            settled = (_class_name(picked.receiver_type)
                       == _class_name(call.receiver_type))
            if picked.is_reverse != call.is_reverse or (
                    picked.method.root is not call.method.root if settled
                    else picked.method.name != call.method.name):
                return False
        if node.op == "!=" and self._own_eq(call):
            return False
        if call.promotion is not None:
            return True
        return self._receives(call, call.receiver_of(lt, rt))

    def _receives(self, call: ResolvedBinop, operand: TpyType) -> bool:
        """Whether the record's receiver is of the operand's class."""
        said = _bare(call.receiver_type)
        if isinstance(operand, IntLiteralType) or is_number_type(operand):
            return is_number_type(said)
        family = view_family_of(said)
        if family is not None and family is view_family_of(operand):
            return True
        if not (isinstance(said, NominalType)
                and isinstance(operand, NominalType)):
            return type(said) is type(operand)
        return (said.qualified_name() == operand.qualified_name()
                or self.ctx.registry.is_subclass_of(operand, said))

    def _own_eq(self, call: ResolvedBinop) -> bool:
        """A `__ne__` inherited from above the class that declares `__eq__`:
        C++ answers `!=` with that `__eq__`."""
        registry = self.ctx.registry
        record = registry.get_record_for_type(
            unwrap_qualifiers(call.receiver_type))
        if call.method.name != "__ne__" or record is None:
            return False
        nearest = next((r.methods for r in (
            record, *registry.iter_ancestor_records(record))
            if "__eq__" in r.methods or "__ne__" in r.methods), {})
        return "__ne__" not in nearest

    def _membership_agrees(self, node: THIRExpr, r: Comparison) -> bool:
        if isinstance(node, THIRTupleMembership):
            return (r.how is CompareHow.ELEMENTS
                    and len(r.parts) == len(node.elements))
        if isinstance(node, THIRCall):
            return r.how is CompareHow.FIELD
        needle, haystack = self._operands(node)
        if isinstance(node, THIRMembership) and (
                node.iter_loop or not node.method_cpp):
            return (r.how is CompareHow.ITERATE and len(r.parts) == 1
                    and r.steps is not None)
        if (r.how is not CompareHow.METHOD
                or r.call.method.name != "__contains__"
                or not r.call.is_reverse
                or not self._receives(r.call, haystack)
                or not self._takes(r.call, node, needle, haystack)):
            return False
        method = r.call.method
        if isinstance(node, THIRMembership):
            return node.method_cpp == call_spelling(method).text
        if isinstance(node, THIRMethodCall):
            if node.stub_callee is not None:
                return (node.stub_callee.identity.declaration
                        is method.root)
            if node.resolved_callee is not None:
                callee = node.resolved_callee
                return (callee.identity.owner == method.root.owning_type_qname
                        and callee.signature.param_types[1:] == tuple(
                            p.type for p in method.params))
        return True

    def _takes(self, call: ResolvedBinop, node: THIRExpr, needle: TpyType,
               haystack: TpyType) -> bool:
        """Whether the lookup's parameter is the lowered number's own type,
        which it has under a conversion that keeps its every value, or the
        elements' where that has the number's every value; a constant may be
        converted to theirs."""
        said = _bare(call.method.params[0].type)
        if not (is_number_type(needle) and is_number_type(said)):
            return True
        elem = IterableHelper(self.ctx).get_iterable_element_type_or_none(
            haystack)
        source = getattr(node, "needle", None)
        if isinstance(source, THIRCoerce):
            source = source.expr
            given = (IntLiteralType(source.value)
                     if isinstance(source, THIRLiteral)
                     and type(source.value) is int
                     else _bare(source.result_type))
            if (is_number_type(given) and said == own_number_type(given)
                    and comparison_type(needle, given) == needle):
                return True
        return said == own_number_type(needle) or (
            elem is not None and said == _bare(elem)
            and (is_number_literal(needle)
                 or comparison_type(said, needle) == said))

    def _operands(self, node: THIRExpr) -> tuple[TpyType, TpyType | None]:
        """The types `node`'s operands lowered at, the haystack on the
        right."""
        if isinstance(node, THIRTupleMembership):
            return _bare(node.left.result_type), None
        if isinstance(node, THIRBinOp):
            return self._operand(node.left), self._operand(node.right)
        if isinstance(node, THIRMethodCall):
            return (_bare(node.args[0].result_type),
                    _bare(node.receiver.result_type))
        if isinstance(node, THIRCall):
            return _bare(node.args[0].result_type), None
        return _bare(node.needle.result_type), _bare(node.receiver.result_type)

    def _operand(self, e: THIRExpr) -> TpyType:
        """The type of `e`; a walrus over a number constant compares as that, a
        name typed as one (a loop variable over constants) as its own type."""
        value = e.value if isinstance(e, THIRWalrus) else e
        if (isinstance(value, THIRName)
                and is_number_literal(value.result_type)):
            return (FLOAT if isinstance(value.result_type, FloatLiteralType)
                    else resolve_int_literals(
                        value.result_type, self.ctx.default_int_for_literal))
        return _bare((value if is_number_literal(value.result_type)
                      else e).result_type)

    def _excuse(self, node: THIRExpr, op: str, r: Comparison) -> str | None:
        if op in ("in", "not in"):
            return None
        lt, rt = self._operands(node)
        if r.how is CompareHow.OPTIONAL:
            if len(r.parts) != 1:
                return None
            (r,) = r.parts
        # The runtime compares the elements of a tuple and the members of a
        # union, so no node says in which order: a runtime that asks the
        # right one first leaves this in use.
        if self._parts_ask_right_first(r):
            return _SUBCLASS_FIRST
        if (r.how is CompareHow.UNION and union_members(lt) is not None
                and node.resolved is not None and node.resolved.is_reverse):
            return _UNION_LEFT
        if r.how is not CompareHow.METHOD:
            return None
        if (self._subclass_first(r) and node.resolved is not None
                and not node.resolved.is_reverse
                and (r.left_first is None
                     or self._same_pick(node, r.left_first.call, lt, rt))):
            return _SUBCLASS_FIRST
        # The class's own `==` answers, picked by C++ beside an inherited
        # user `__ne__`, by the lowering beside a builtin's.
        if op == "!=" and self._own_eq(r.call):
            return _OWN_EQ
        # The lowering knows no `_hidden_from_operators` method, so it picks the other
        # one that answers the operator.
        pick = node.resolved
        calls = [c.call for c in (r, r.left_first) if c is not None]
        return (_HIDDEN if pick is not None
                and any(c.method.hidden_from_operators for c in calls)
                and (op == "!=" and pick.method.name == "__eq__"
                     or pick.is_reverse and pick.method.name
                     == COMPARE_TO_REFLECTED_METHOD[op]) else None)

    def _subclass_first(self, r: Comparison) -> bool:
        """A comparison Python asks the right operand first in, since its
        class is a strict subclass of the left's."""
        call = r.call
        if call is None or not call.is_reverse or not call.method.params:
            return self._parts_ask_right_first(r)
        left = unwrap_qualifiers(call.method.params[0].type)
        right = unwrap_qualifiers(call.receiver_type)
        return any(self.ctx.registry.is_subclass_of(right, t)
                   for t in union_members(left) or (left,))

    def _parts_ask_right_first(self, r: Comparison) -> bool:
        return any(map(self._subclass_first, r.parts + r.order_parts))

    # -- loops

    def _loop_names_what_runs(
            self, node: TpyForEach | TpyComprehensionGenerator,
            steps: LoopSteps) -> None:
        """Two `__iter__`s sema's record names wrongly, for any lowering."""
        fi = steps.iter_fi
        if steps.how is not LoopHow.STEP_SOURCE or fi is None:
            return
        source = unwrap_qualifiers(self.ctx.get_expr_type(node.iterable))
        record = self.ctx.registry.get_record_for_type(source)
        if fi.body is None:
            if record is not None and any(
                    m.body is not None
                    for parent in self.ctx.registry.iter_ancestor_records(
                        record)
                    for m in parent.methods.get("__iter__", ())):
                self.used.add(_SYNTHESIZED_ITER)
        elif not _returns_only_self(fi.body):
            self.used.add(_OTHER_OF_CLASS)

    def _loop(self, node: THIRForEach | THIRForIterProto,
              loops: dict[object, list[bool]]) -> None:
        source = node.iterable
        taken = isinstance(source, THIRConsumingIter)
        if taken:
            source = source.value
        consumes = source.loc and loops.get(_at(source.loc))
        if not consumes:
            self._unrecorded(source.loc)
        elif taken in consumes:
            self.tally["operator only"] += 1
        else:
            self.problems.append(
                f"{self.mod.name}:{node.loc.line}: 'for': the source is"
                f" {'' if taken else 'not '}taken over in the lowering and"
                " the record says the opposite")

    def _frame_loops(self, frame: object) -> None:
        """A frame asks the record whether a loop steps its source by its own
        `__next__`, so this finds a strategy it picks without asking."""
        for loop, uid in frame.for_uid_map.items():
            info = frame.for_info_by_uid.get(uid)
            if info is None:
                continue
            steps = self.ctx.loop(loop)
            self.tally["operator only"] += 1
            calls_iter = steps.how is LoopHow.CALL_ITER and not steps.consumes
            if not steps.steps_by_own_next and not calls_iter:
                continue
            if (info.strategy == "next") is calls_iter:
                self._wrong(loop.iterable.loc, "for",
                            f"uses strategy {info.strategy}", [steps])
            elif not calls_iter and steps.iter_fi is not None and (
                    steps.iter_fi.body is not None):
                self.used.add(_SELF_ITER)


def _at(loc: object) -> tuple | None:
    return loc and (loc.line, loc.column, loc.end_line, loc.end_column)


_FIELDS: dict[type, tuple[str, ...]] = {}


def _nodes(lowered: LoweredModule) -> Iterator[object]:
    """Every THIR node of every body and initializer of the module, a
    frame's leaves included, each once."""
    stack: list[object] = [
        lowered.thir_functions, lowered.thir_constructors,
        lowered.thir_inherited_constructors, lowered.thir_resumable_frames,
        lowered.thir_resumables, lowered.thir_top_level, lowered.final_inits,
        lowered.class_constants, lowered.defaults]
    seen: dict[int, object] = {}
    while stack:
        v = stack.pop()
        if isinstance(v, (tuple, list)):
            stack.extend(v)
            continue
        if isinstance(v, (Mapping, IdentityMap)):
            stack.extend(v.values())
            continue
        kind = type(v)
        if not kind.__module__.startswith("tpyc.thir.") or id(v) in seen:
            continue
        names = _FIELDS.get(kind)
        if names is None:
            names = _FIELDS[kind] = (
                tuple(f.name for f in fields(kind))
                if hasattr(kind, "__dataclass_fields__") else ())
        seen[id(v)] = v
        yield v
        stack.extend(x for n in names if (x := getattr(v, n)) is not None
                     and not isinstance(x, (str, int)))


def _operator(node: object, negated: bool) -> str | None:
    """The operator `node` lowered from. A plain call is one only where a
    membership test is recorded at its location."""
    if isinstance(node, THIRBinOp):
        return node.op if node.op in COMPARISONS else None
    if isinstance(node, THIRMethodCall):
        return "not in" if negated else "in"
    if isinstance(node, THIRCall) and node.callee == "in":
        template = node.cpp_template or ""
        return ("not in" if template.startswith("(!")
                or template.endswith("false)") else "in")
    if isinstance(node, (THIRMembership, THIRStrMembership,
                         THIRTupleMembership)):
        return "not in" if node.negate else "in"
    return None


def _names_method(node: THIRExpr) -> bool:
    if isinstance(node, THIRBinOp):
        return node.resolved is not None and node.template_override is None
    if isinstance(node, THIRMethodCall):
        return (node.stub_callee or node.resolved_callee) is not None
    return isinstance(node, THIRMembership) and bool(node.method_cpp)


def _negates(op: str, r: Comparison) -> bool:
    """Whether the record of `op` has to say `negated`."""
    if op == "not in":
        return True
    return op == "!=" and (
        r.how in (CompareHow.ELEMENTS, CompareHow.SAME_OBJECT)
        or r.how is CompareHow.METHOD and r.call.method.name == "__eq__")


def _has_parts(r: Comparison, *operands: TpyType) -> bool:
    """Whether the record has the comparisons its elements or members make."""
    if r.how is CompareHow.ELEMENTS:
        return len(r.parts or r.order_parts) == len(operands[0].element_types)
    return bool(r.parts) or not any(map(union_members, operands))


def _bare(t: TpyType) -> TpyType:
    t = unwrap_qualifiers(t)
    if isinstance(t, OptionalType):
        t = unwrap_qualifiers(t.inner)
    return t.base_type if isinstance(t, LiteralType) else t


def _class_name(t: TpyType) -> str:
    t = _bare(t)
    return (t.qualified_name() if isinstance(t, NominalType)
            else type(t).__name__)


# What `::std::cmp_*` says of the operator, as Python spells it.
_CMP = {"equal": "==", "not_equal": "!=", "less": "<", "less_equal": "<=",
        "greater": ">", "greater_equal": ">="}


def _rounds(t: TpyType, other: TpyType) -> str:
    """"rounds" where `t` is an integer that float `other` may not have."""
    floats = float_traits_of(FLOAT if isinstance(other, FloatLiteralType)
                             else other)
    if floats is None:
        return ""
    if isinstance(t, IntLiteralType):
        exact = t.value is None or floats.rounded(t.value) == t.value
    else:
        bits = int_traits_of(_number(t))
        exact = (not is_big_int_type(t) if bits is None else
                 bits.bits - bits.signed <= floats.significand_bits)
    return "" if exact else "rounds"


def _wraps(t: TpyType, other: TpyType) -> str:
    """"wraps" where a C++ operator converts signed `t`, which may be
    negative, to the type of unsigned `other`."""
    unsigned = int_traits_of(_number(other))
    if unsigned is None or unsigned.signed or unsigned.bits < 32:
        return ""
    if isinstance(t, IntLiteralType):
        # A literal is an int, a long where that is too small, or else a
        # BigInt, which converts nothing.
        signed = t.value is not None and -2**63 <= t.value < 0
        bits = 32 if signed and t.value >= -2**31 else 64
    else:
        traits = int_traits_of(_number(t))
        signed = traits is not None and traits.signed
        bits = traits.bits if signed else 0
    return "wraps" if signed and unsigned.bits >= bits else ""


def _number(t: TpyType) -> TpyType:
    return enum_info_of(t).underlying_type if is_int_enum_type(t) else t


def _compares_numbers(node: THIRBinOp, call: ResolvedBinop, lt: TpyType,
                      rt: TpyType) -> bool:
    """Whether the record runs the operator the C++ does, at the type the
    operands the lowering built compare in."""
    said = re.search(r"::std::cmp_(\w+)", node.template_override or "")
    if said is not None and _CMP[said[1]] != node.op:
        return False
    at = _bare(call.receiver_type)
    if isinstance(lt, IntLiteralType) and isinstance(rt, IntLiteralType):
        holds = comparison_type(at, lt) == comparison_type(at, rt) == at
    else:
        holds = comparison_type(lt, rt) == at
    return (holds and call.method.name in (BINOP_TO_METHOD[node.op],
                                           "__eq__" if node.op == "!="
                                           else None)
            and not call.is_reverse
            and _bare(call.method.params[0].type) == at)


def _returns_only_self(func: TpyFunction) -> bool:
    returned: list[object] = []
    walk_body_stmts(func.body, lambda e: None, lambda s: (
        returned.append(s.value) if isinstance(s, TpyReturn) else None))
    return all(isinstance(v, TpyName) and v.name == "self" for v in returned)


def _rendered(node: THIRExpr) -> str:
    if isinstance(node, THIRBinOp):
        if node.template_override is not None:
            return node.template_override
        if node.resolved is not None:
            return _pick(node.resolved)
        return "the C++ operator"
    if isinstance(node, (THIRMembership, THIRMethodCall)):
        return node.method_cpp or "iterates"
    return type(node).__name__


def _pick(call: ResolvedBinop) -> str:
    side = "right" if call.is_reverse else "left"
    return f"{call.receiver_type}.{call.method.name} of the {side} operand"


def _show(r: object) -> str:
    if isinstance(r, LoopSteps):
        return f"{r.how.name} (consumes: {r.consumes})"
    if r.how is CompareHow.METHOD:
        return "not " * r.negated + _pick(r.call)
    parts = ", ".join(sorted({_show(p) for p in r.parts}))
    return f"{r.how.name}({parts})" if parts else r.how.name


def check_lowered_operations(
        lowered: list[tuple[CompiledModule, LoweredModule]],
        case: str, counted: Collection[str]) -> dict[str, int]:
    """Raise for an operation the lowering renders otherwise than its record
    says, but for `EXCEPTIONS`; how many of the modules named in `counted`
    were compared, for the summary."""
    problems: list[str] = []
    used: set[str] = set()
    tally: Counter[str] = Counter()
    for mod, low in lowered:
        _Check(mod, low, problems, used,
               tally if mod.name in counted else Counter()).run()
    if case == EXCEPTIONS_CASE:
        problems += [f"exception '{e}' is no longer needed: delete it"
                     f" and update {bug}"
                     for e, bug in EXCEPTIONS.items() if e not in used]
    if problems:
        raise AssertionError("operation records against the lowering:\n"
                             + "\n".join(problems))
    return dict(tally)
