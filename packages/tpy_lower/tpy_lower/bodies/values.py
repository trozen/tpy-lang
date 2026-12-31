"""Expressions."""

from __future__ import annotations

import math
import struct
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction

from tpy_thir import (
    INTEGERS, NUMBERS, BigInt, Block, Bool, Borrow, Call, Check, ClassType, Convert, Copy, Field,
    Fixed, FixedInt, Float, FuncId, FunctionDecl, FunctionKind, Global, Index, Literal, Local,
    LocalDecl, LocalKind, Logic, LogicOp, Move, Node, Op, Operation, Place, Pointee, Read, Ref,
    Store, Type, TypeVar, Typing, Value, always_fits, checks_of, takes, target_of,
)

from .. import sema
from ..errors import MissingFact, NotSupported

N = typing.TypeVar("N", bound=Node)

_ARITHMETIC = {"+": Operation.ADD, "-": Operation.SUB, "*": Operation.MUL,
               "div": Operation.TRUEDIV, "//": Operation.FLOORDIV, "%": Operation.MOD}
_COMPARISONS = {"==": Operation.EQ, "!=": Operation.NE, "<": Operation.LT, "<=": Operation.LE,
                ">": Operation.GT, ">=": Operation.GE}
_LOGIC = {"&&": LogicOp.AND, "||": LogicOp.OR}
_WRITTEN = {"&&": "and", "||": "or", "!": "not", "div": "/"}


@dataclass(frozen=True)
class Names:
    """What a body can name: the functions and variables of the program.

      `index`: the declarations, the globals of the modules that are lowered among
          them.
      `use`: is told of every function that is called, and at which line; it gives
          the function's name in THIR.
      `untyped`: the globals of which it is noted already why they have no type.
      `codes`: the code of each module: the defaults of a function belong to its own.
    """
    index: Index
    use: Callable[[sema.FunctionInfo, int | None], FuncId]
    untyped: frozenset[Place] = frozenset()
    codes: Mapping[str, sema.Code] = field(default_factory=dict)


@dataclass
class Values:
    """Lowers the expressions of one body."""
    code: sema.Code
    names: Names
    decl: FunctionDecl
    # Of which it is noted already why they have no type.
    untyped: frozenset[Place]
    hidden: list[LocalDecl] = field(default_factory=list)
    # By id, as equal nodes stand at several lines; the node is kept so that no
    # other gets its id.
    lines: dict[int, tuple[Node, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.typing = Typing(self.names.index, self.decl)

    def at(self, line: int | None, node: N) -> N:
        if line is not None:
            self.lines[id(node)] = node, line
        return node

    # ---------------------------------------------------------------- places

    def meant(self, name: str) -> Local | Global:
        """The variable that a name means in this body."""
        if name in self.code.locals:
            return Local(name)
        return Global(self.code.module, None, name)

    def place(self, name: str, line: int | None) -> Place:
        """The same where the variable has a type."""
        found = self.meant(name)
        if self.typing.place(found) is not None:
            return found
        if found in self.untyped or isinstance(found, Local):
            # What binds it is refused, too: a `with`, or a value of another type.
            raise NotSupported(line, f"the variable {name}" if sema.is_named(self.code, name)
                               else "this argument")
        if sema.is_variable(self.code, name):
            raise NotSupported(line, f"the variable {name}" if self.code.file.is_entry_point
                               else f"{name}, a variable of an imported module,")
        raise NotSupported(line, f"the name {name} as a value")

    def place_type(self, place: Place, line: int | None) -> Type:
        t = self.typing.place(place)
        if t is None:
            raise MissingFact(line, f"type of {place}", "the lowering")
        return t

    def hidden_local(self, t: Type) -> Local:
        """A new variable, which the source does not name."""
        name = f"_h{len(self.hidden)}"
        while name in self.typing.locals:
            name = f"_{name}"
        self.hidden.append(LocalDecl(name, t, LocalKind.HIDDEN))
        self.typing.locals[name] = t
        return Local(name)

    def _hidden(self, value: Value, line: int | None) -> Store:
        """Puts a value into a variable of its own."""
        return self.at(line, Store(self.hidden_local(self._type(value, line)), value))

    def field(self, e: sema.syntax.TpyFieldAccess) -> Field:
        """The place `obj.name`. A new object has none before it is lent."""
        line = sema.syntax.line_of(e)
        sema.syntax.only(e, "obj", "field", "is_write_target")
        obj = self._object(e.obj)
        if obj is None:
            raise NotSupported(line, sema.syntax.shown(e))
        # A name that is the object itself is lent only to be looked into at once.
        of = obj.place if isinstance(obj, Borrow) else self.at(line, Pointee(obj))
        return self.at(line, Field(of, e.field))

    def _object(self, e: sema.syntax.TpyExpr) -> Value | None:
        """A reference to the object that `e` gives; None: that is no object."""
        value, line = self.value(e), sema.syntax.line_of(e)
        t = self._type(value, line)
        if not isinstance(t, (Ref, ClassType)):
            return None
        return self.due(value, t if isinstance(t, Ref) else Ref(t), line)

    def held(self, place: Field, line: int | None) -> Store:
        """Puts the reference by which a field is reached into a variable of its own."""
        of = place.place
        return self._hidden(of.value if isinstance(of, Pointee) else
                            self.at(line, Borrow(of)), line)

    # ---------------------------------------------------------------- values

    def due(self, value: Value, want: Type, line: int | None,
            taken: Callable[[], sema.Answer] | None = None) -> Value:
        """A value where something of the type `want` is due. Where the program converts one,
        the analysis has said so, and it is converted already. `taken`: how the place gets an
        object of its own, where it is to have one."""
        t = self._type(value, line)
        if isinstance(want, (Ref, ClassType)) and target_of(t) == target_of(want):
            return self._given(value, t, want, line, taken)
        if t != want:
            raise MissingFact(line, "conversion to the type that is due", "the analysis")
        return value

    def _given(self, value: Value, t: Type, want: Ref | ClassType, line: int | None,
               taken: Callable[[], sema.Answer] | None) -> Value:
        """An object, or a reference to one, as what is due: the one place that moves, copies
        or lends an object."""
        if isinstance(want, Ref):
            if isinstance(t, ClassType):
                # Until when the object lives is decided after the lowering.
                new = self._hidden(value, line)
                return self.at(line, Block((new,), self.at(line, Borrow(new.place))))
            if takes(want, t):
                return value
            raise MissingFact(line, "copy of a readonly object", "the analysis")
        if t == want:
            return value
        how = taken() if taken is not None else None
        if how is sema.Answer.MOVED:
            return self.at(line, Move(value.place if isinstance(value, Borrow) else
                                      self.at(line, Pointee(value))))
        if how is sema.Answer.COPIED:
            return self.at(line, Copy(value))
        raise MissingFact(line, "object to hand over", "the analysis")

    def into(self, value: Value, want: Type, line: int | None) -> Value:
        """A value as the type `want`, which the analysis has said that it is taken as."""
        t = self._type(value, line)
        if t == want:
            return value
        if not isinstance(t, NUMBERS) or not isinstance(want, NUMBERS) \
                or isinstance(t, Float) and isinstance(want, INTEGERS):
            raise NotSupported(line, "a conversion from one type to another")
        return self.convert(value, want, line)

    def convert(self, value: Value, want: Type, line: int | None) -> Value:
        """The same number as another type, also where a float loses its fraction: the one
        place that converts. A constant is one of the new type at once."""
        t = self._type(value, line)
        if t == want:
            return value
        if isinstance(value, Literal) and isinstance(value.value, (int, float)):
            number = _as(value.value, want)
            if number is not None:
                return self.at(line, Literal(number, want))
        if isinstance(t, BigInt) and isinstance(want, Float):
            raise NotSupported(line, "a conversion of an int to a float")
        if isinstance(t, Float) and isinstance(want, BigInt):
            raise NotSupported(line, "a conversion of a float to an int")
        checked = isinstance(want, INTEGERS) and not always_fits(t, want)
        return self.at(line, Convert(value, want, checked))

    def _type(self, value: Value, line: int | None) -> Type:
        t = self.typing.value(value)
        if t is None:
            raise MissingFact(line, "type of a value", "the lowering")
        return t

    def value(self, e: sema.syntax.TpyExpr, literal: Type | None = None) -> Value:
        """`literal`: the type of `e` where it is a literal, when its place in the
        source says more than `e` itself."""
        line = sema.syntax.line_of(e)
        return self.at(line, self._value(e, line, literal))

    def test(self, e: sema.syntax.TpyExpr) -> Value:
        """What decides an `if`, a `while`, an `and`."""
        line = sema.syntax.line_of(e)
        value = self.value(e) if e.truth_test is None else None
        if value is None or self._type(value, line) != Bool():
            raise NotSupported(line, "the truth of anything but a bool")
        return value

    def _value(self, e: sema.syntax.TpyExpr, line: int | None, literal: Type | None) -> Value:
        number = sema.constant(self.code, e)
        if number is not None:
            if literal is None:
                literal = sema.body_type(self.code, sema.expression_type(self.code, e), line)
            return _constant(number, literal, line)
        if isinstance(e, sema.syntax.TpyCoerce):
            sema.syntax.only(e, "expr", "actual_type", "expected_type", "coercion", "context_kind",
                             "context_msg", "by_step")
            value = self.value(e.expr, literal)
            want = sema.body_type(self.code, e.expected_type, line)
            return (self.due if isinstance(want, Ref) else self.into)(value, want, line)
        if isinstance(e, sema.syntax.TpyBoolLiteral):
            return Literal(e.value, Bool())
        if isinstance(e, (sema.syntax.TpyStrLiteral, sema.syntax.TpyBytesLiteral)):
            sema.syntax.only(e, "value")
            return Literal(e.value, sema.body_type(
                self.code, sema.expression_type(self.code, e), line))
        if isinstance(e, sema.syntax.TpyName):
            sema.syntax.only(e, "name")
            place = self.place(e.name, line)
            is_object = isinstance(self.place_type(place, line), ClassType)
            return Borrow(place) if is_object else Read(place)
        if isinstance(e, sema.syntax.TpyFieldAccess):
            return Read(self.field(e))
        if isinstance(e, sema.syntax.TpyUnaryOp):
            return self._unary(e, line)
        if isinstance(e, sema.syntax.TpyBinOp):
            return self._binary(e, line)
        if isinstance(e, sema.syntax.TpyChainedCompare):
            return self._chain(e, line)
        if sema.is_call(e):
            return self._call(e, line)
        if isinstance(e, sema.syntax.TpyMethodCall):
            return self._method_call(e, line)
        raise NotSupported(line, sema.syntax.shown(e))

    # ------------------------------------------------------------- operators

    def _unary(self, e: sema.syntax.TpyUnaryOp, line: int | None) -> Value:
        sema.syntax.only(e, "op", "operand", "resolved_unaryop")
        if e.op == "!":
            return Op(Operation.NOT, (self.test(e.operand),), frozenset(), Bool())
        if e.op not in ("-", "+"):
            raise NotSupported(line, f"the operator {e.op}")
        self._number(sema.picked_unary(e), e.op, line)
        result = sema.body_type(self.code, sema.result_type(self.code, e), line)
        value = self.into(self.value(e.operand), result, line)
        return self._arithmetic(Operation.NEG, (value,), result, line) if e.op == "-" else value

    def _binary(self, e: sema.syntax.TpyBinOp, line: int | None) -> Value:
        if e.op not in (*_LOGIC, *_COMPARISONS, *_ARITHMETIC):
            raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)}")
        sema.syntax.only(e, "left", "op", "right", "resolved_binop", "divisor_non_zero")
        if e.op in _LOGIC:
            return Logic(_LOGIC[e.op], self.test(e.left), self.test(e.right))
        if e.op in _COMPARISONS:
            return self._compare(e)
        return self.arithmetic(e, e.left, e.right, line)

    def arithmetic(self, e: sema.syntax.TpyBinOp | sema.syntax.TpyAugAssign,
                   left: sema.syntax.TpyExpr, right: sema.syntax.TpyExpr,
                   line: int | None, at: Place | None = None) -> Value:
        """`left op right`, also where it is written `left op= right`. Python has whole
        numbers of any size: the operation is one on numbers of its result's type, and the
        operands are converted to that. Only `/` of two whole numbers is not: it gives the
        float next to the exact quotient, which the quotient of two floats is not always.
        An operator of any other type is a call of the method that the analysis picked.
        `at`: the place of `left`, where that has been looked up."""
        if e.op not in _ARITHMETIC:
            raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)}")
        def first() -> Value:
            return self.value(left) if at is None else self.at(line, Read(at))

        picked = sema.picked(self.code, e)
        result = sema.body_type(self.code, sema.result_type(self.code, e), line)
        if not isinstance(result, NUMBERS):
            if e.op != "+":
                raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)} on anything "
                                         "but numbers")
            return self._method(picked, first(), self.value(right), line)
        values = [first(), self.value(right)]
        wants = [result, result]
        if e.op == "div" and all(isinstance(self._type(v, line), INTEGERS) for v in values):
            wants = [self._number(t, e.op, line) for t in (picked.left, picked.right)]
        return self._arithmetic(_ARITHMETIC[e.op], tuple(
            self.into(v, t, line) for v, t in zip(values, wants)), result, line,
            sema.never_zero(e))

    def _number(self, t: sema.TpyType | None, op: str, line: int | None) -> Type:
        """What the method behind an operator takes, where that is a number's own."""
        found = sema.body_type(self.code, t, line)
        if not isinstance(found, NUMBERS):
            raise NotSupported(line, f"the operator {op} on anything but numbers")
        return found

    def _arithmetic(self, op: Operation, args: tuple[Value, ...], result: Type,
                    line: int | None, never_zero: bool = False) -> Value:
        checks = checks_of(op, [self._type(a, line) for a in args], result)
        by = args[-1]
        if Check.ZERO_DIVISION in checks:
            known = by.value if isinstance(by, Literal) else None
            if never_zero or known:
                checks -= {Check.ZERO_DIVISION}
            if op is Operation.FLOORDIV and known not in (None, -1):
                # Of all whole quotients only one by -1 can be too large.
                checks -= {Check.OVERFLOW}
        return Op(op, args, checks, result)

    def _compare(self, e: sema.syntax.TpyBinOp, left: Value | None = None,
                 right: Value | None = None) -> Value:
        """`left`, `right`: the operand where it has run already."""
        line = sema.syntax.line_of(e)
        picked = sema.compared(self.code, e)
        own = self._operand_types(e)
        wants = [sema.body_type(self.code, t, line) for t in (picked.left, picked.right)]
        args = tuple(
            self.into(v if v is not None else self.value(x, literal), t, line)
            for v, x, literal, t in zip((left, right), (e.left, e.right), own, wants))
        if not all(isinstance(t, (*NUMBERS, Bool)) for t in wants):
            return self.at(line, self._method(picked, *args, line))
        return self.at(line, Op(_COMPARISONS[e.op], args, frozenset(), Bool()))

    def _method(self, picked: sema.Picked, left: Value, right: Value, line: int | None) -> Call:
        """An operator as a call of its method."""
        if not picked.on_left:
            raise NotSupported(line, f"the operator of {picked.method.name}")
        fid = self.names.use(picked.method, line)
        fn = self.names.index.functions[fid]
        args = tuple(self.due(v, p.type, line)
                     for v, p in zip((left, right), fn.params, strict=True))
        return Call(Fixed(fid), (), args, fn.result)

    def _operand_types(self, e: sema.syntax.TpyBinOp) -> list[Type]:
        line = sema.syntax.line_of(e)
        return [sema.body_type(self.code, t, line) for t in sema.operands(self.code, e)]

    def _chain(self, e: sema.syntax.TpyChainedCompare, line: int | None) -> Value:
        """`a < b < c` is `a < b and b < c`, but `b` runs once: what may differ the
        next time is read from a hidden variable."""
        sema.syntax.only(e, "left", "ops", "comparators", "pairs")
        if e.pairs is None:
            raise MissingFact(line, "pairs of a chained comparison", "the analysis")
        for pair in e.pairs:
            sema.syntax.only(pair, "left", "op", "right", "resolved_binop")
        # Each comparison but the last, and the steps that run before it.
        links: list[tuple[Value, tuple[Store, ...]]] = []
        left: Value | None = None
        for pair in e.pairs[:-1]:
            own = self._operand_types(pair)
            if left is None:
                left = self.value(pair.left, own[0])
            right = self.value(pair.right, own[1])
            if _stays(right):
                links.append((self._compare(pair, left, right), ()))
                # From the source again: a literal may have another type there.
                left = None
                continue
            steps = []
            if not _stays(left):
                # It runs before the middle does.
                steps.append(self._hidden(left, line))
                left = self.at(line, Read(steps[0].place))
            steps.append(self._hidden(right, line))
            middle = steps[-1].place
            links.append((self._compare(pair, left, self.at(line, Read(middle))), tuple(steps)))
            left = self.at(line, Read(middle))
        found = self._compare(e.pairs[-1], left)
        for comparison, before in reversed(links):
            found = self.at(line, Logic(LogicOp.AND, comparison, found))
            if before:
                found = self.at(line, Block(before, found))
        return found

    # ----------------------------------------------------------------- calls

    def _call(self, e: sema.Call, line: int | None) -> Value:
        given = sema.converted(e)
        if given is not None:
            want = sema.body_type(self.code, sema.expression_type(self.code, e), line)
            number = sema.constant(self.code, given)
            if number is not None and isinstance(want, Float):
                # At once, not by way of the type that the constructor takes.
                return _constant(number, want, line)
            value = self.value(given)
            if not all(isinstance(t, NUMBERS) for t in (want, self._type(value, line))):
                of, to = (sema.type_name(self.code, x) for x in (given, e))
                raise NotSupported(line, f"a conversion of {of} to {to}")
            return self.convert(value, want, line)
        return self._called(e, (), line)

    def _method_call(self, e: sema.syntax.TpyMethodCall, line: int | None) -> Value:
        sema.callee(e)
        receiver = self._object(e.obj)
        if receiver is None:
            raise NotSupported(line, sema.syntax.shown(e))
        return self._called(e, (receiver,), line)

    def _called(self, e: sema.syntax.TpyCall | sema.syntax.TpyMethodCall,
                receiver: tuple[Value, ...], line: int | None) -> Value:
        """A call of a function, of a class, or with a `receiver` of a method."""
        fid = self.names.use(sema.callee(e), line)
        fn = self.names.index.functions[fid]
        new = fn.kind is FunctionKind.INIT
        if new and receiver:
            raise NotSupported(line, "a call of __init__")
        if new:
            sema.refuse_unmovable(self.code, e)
        first = int(new or bool(receiver))
        args = [self.due(r, p.type, line) for r, p in zip(receiver, fn.params)]
        # What a parameter asks for by a protocol alone has the type of what it is given.
        given_types: dict[str, Type] = {}
        # What a method is called on runs before all that it is given.
        turns = [(-1, k) for k in range(len(receiver))]
        given = zip(fn.params[first:], sema.arguments(e), strict=True)
        for k, (p, a) in enumerate(given):
            if a.turn is None:
                args.append(self._default(self.names.codes[fid.module], a.value, p.type, line))
                continue
            turns.append((a.turn, len(args)))
            value, want = self.value(a.value), target_of(p.type)
            if isinstance(want, TypeVar):
                name, want = want.name, self._type(value, line)
                if isinstance(want, (Ref, ClassType)):
                    raise NotSupported(line, "an object as this argument")
                given_types[name] = want
            else:
                want = p.type if isinstance(want, ClassType) else want
            args.append(self.due(value, want, line, lambda: sema.taken(self.code, e, "param", k)))
        written = [k for _, k in sorted(turns)]
        order = None
        if written != sorted(written):
            order = *written, *sorted(set(range(len(args))) - set(written))
        types = tuple(given_types[p.name] for p in fn.type_params)
        result = target_of(fn.params[0].type) if new else fn.result
        return Call(Fixed(fid, new), types, tuple(args), result, order=order)

    def _default(self, code: sema.Code, e: sema.syntax.TpyExpr, want: Type, line: int | None
                 ) -> Value:
        value = sema.default(code, e)
        if value is None:
            raise NotSupported(line, "a default that is no constant")
        t = sema.body_type(code, sema.expression_type(code, e), line)
        found = (Literal(value, t) if isinstance(value, (bool, str, bytes))
                 else _constant(value, t, line))
        # The analysis does not say this conversion.
        return self.into(self.at(line, found), want, line)


def _constant(number: int | float, t: Type, line: int | None) -> Literal:
    """A constant whose place gives it the type `t`."""
    found = _as(number, t)
    if found is None and isinstance(number, int) and isinstance(t, Float):
        raise NotSupported(line, "a whole number too large for a float")
    if found is None:
        raise NotSupported(line, f"the constant {number} as another type than its own")
    return Literal(found, t)


def _stays(v: Value) -> bool:
    """Whether `v` is the same whichever part of a comparison reads it: a constant or a
    variable of the function."""
    return isinstance(v, Literal) or isinstance(v, Read) and isinstance(v.place, Local)


def _as(number: int | float, t: Type) -> int | float | None:
    """A constant as one of the type `t`, as the program would convert it. None: it has to be
    converted at run time, where it fails or loses its fraction."""
    if isinstance(t, BigInt):
        return number if isinstance(number, int) else None
    if isinstance(t, FixedInt):
        low = -(1 << t.bits - 1) if t.signed else 0
        return number if isinstance(number, int) and low <= number < low + (1 << t.bits) else None
    if not isinstance(t, Float):
        return None
    try:
        if t.bits == 32 and isinstance(number, int):
            # At once to the 24 bits it has: by way of a `float` it would be rounded twice.
            unit = 1 << max(abs(number).bit_length() - 24, 0)
            number = round(Fraction(number, unit)) * unit
        found = float(number)
        if t.bits == 32 and math.isfinite(found):
            [found] = struct.unpack("f", struct.pack("f", found))
    except OverflowError:
        return None
    return found
