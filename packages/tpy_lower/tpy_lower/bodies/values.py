"""Expressions."""

from __future__ import annotations

import typing
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from tpy_thir import (
    INTEGERS, NUMBERS, BigInt, Block, Bool, Borrow, Bytes, Call, Check, ClassId, ClassType, Convert,
    Copy, ExprStmt, Field, Fixed, Float, FuncId, FunctionDecl, FunctionKind, Global, Index,
    Literal, Local, LocalDecl, LocalKind, Logic, LogicOp, Move, Node, Op, Operation, Place, Pointee,
    Read, Ref, Stmt, Store, Str, Type, TypeVar, Typing, Value, always_fits, checks_of,
    new_object, takes, target_of, values_in, walk,
)

from .. import sema
from ..constants import as_type, literal_of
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
    """What a body or a start value can name: the functions and variables of the program.

      `index`: the declarations, the globals of the modules that are lowered among
          them.
      `use`: is told of every function that is called, and at which line; it gives
          the function's name in THIR.
      `constructor`: the same for the constructor of a class, declared or not.
      `default`: what the parameter of this number has where a call leaves it out, for a call
          at this line.
      `variable`: is told of each variable of a class and each constant that is named, and at
          which line.
      `untyped`: the globals of which it is noted already why they have no type.
      `imported`: of each module of the user the names that an import brings a variable by.
    """
    index: Index
    use: Callable[[sema.FunctionInfo, int | None], FuncId]
    constructor: Callable[[ClassId, int | None], FuncId]
    default: Callable[[FuncId, int, int | None], Value]
    variable: Callable[[Global, int | None], None]
    untyped: frozenset[Place] = frozenset()
    imported: frozenset[Place] = frozenset()

    def is_constant(self, place: Place) -> bool:
        """Whether nothing that runs changes the variable. `Index.is_constant` knows it only when
        each has its start value, which the lowering makes."""
        return isinstance(place, Global) and place in self.index.finals


@dataclass
class Values:
    """Lowers the expressions of one body, or with `decl` None of a start value."""
    code: sema.Code
    names: Names
    decl: FunctionDecl | None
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

    def written(self, name: str, line: int | None) -> None:
        """Refuses a statement that gives an imported variable another value. Python has one
        variable then, which is the other module's until that runs; C++ would have two."""
        if self.meant(name) in self.names.imported:
            raise NotSupported(line, f"a write of {name}, an imported variable,")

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

    def hidden_store(self, value: Value, line: int | None) -> Store:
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

    def variable(self, e: sema.syntax.TpyExpr) -> tuple[Global, Value | None] | None:
        """The variable of a class or the constant of a module that `e` names, and what runs
        before it is looked up: the `f()` of `f().n`. None: it names something else."""
        found, line = sema.global_of(self.code, e, self.names.index.finals), sema.syntax.line_of(e)
        if found is None:
            return None
        self.names.variable(found, line)
        obj = e.obj if isinstance(e, sema.syntax.TpyFieldAccess) and found.owner is not None \
            else None
        return (self.at(line, found),
                self.value(obj) if obj is not None and not by_name(obj) else None)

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
        return self.hidden_store(of.value if isinstance(of, Pointee) else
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
                new = self.hidden_store(value, line)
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
        if how is sema.Answer.NEW and isinstance(value, Borrow) and any(
                new_object(v) is not None for v in values_in(value.place)):
            # `f(1).p`, a part of an object that is there for this statement only.
            return self.at(line, Move(value.place))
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
            number = as_type(value.value, want)
            if number is not None:
                return self.at(line, Literal(number, want))
        if isinstance(t, Float) and isinstance(want, BigInt):
            raise NotSupported(line, "a conversion of a float to an int")
        # A float that becomes a shorter one is rounded, or infinite.
        checked = not always_fits(t, want) and not (
            isinstance(t, Float) and isinstance(want, Float))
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

    # ----------------------------------------------------------------- truth

    def truth(self, e: sema.syntax.TpyExpr, by: sema.syntax.TpyExpr | None = None) -> Value:
        """Whether `e` is true, wherever that is asked: `by` is the `not e` or `bool(e)`, None
        for a condition. Each operand of an `and` or `or` is tested once, in `bool(a and b)`, too,
        where CPython tests the value of the whole again
        (BUGS.md#bool-select-tests-selected-once)."""
        line = sema.syntax.line_of(e)
        if isinstance(e, sema.syntax.TpyBinOp) and e.op in _LOGIC:
            sema.syntax.only(e, "left", "op", "right")
            return self.at(line, Logic(_LOGIC[e.op], self.truth(e.left), self.truth(e.right)))
        value = self.value(e)
        t = self._type(value, line)
        if t == Bool():
            return value
        if not isinstance(t, (Ref, ClassType)):
            raise NotSupported(line, "the truth of anything but a bool")
        found = sema.truth(e, by or e)
        if found.method is None:
            true = self.at(line, Literal(True, Bool()))
            # What gives the object still runs.
            return true if by_name(e) else self.at(line, Block(
                (self.at(line, ExprStmt(value)),), true))
        test = self._run(found.method, (value,), line)
        if found.check is None:
            return test
        fid = self.names.use(found.check, line)
        return self.at(line, Call(Fixed(fid), (self._type(test, line),), (test,),
                                  self.names.index.functions[fid].result))

    def _value(self, e: sema.syntax.TpyExpr, line: int | None, literal: Type | None) -> Value:
        number = sema.constant(self.code, e)
        if number is not None:
            if literal is None:
                literal = sema.body_type(self.code, sema.expression_type(self.code, e), line)
            return literal_of(number, literal, line)
        if isinstance(e, sema.syntax.TpyCoerce):
            return self._coerced(e, self.value(e.expr, literal))
        if isinstance(e, sema.syntax.TpyBoolLiteral):
            return Literal(e.value, Bool())
        if isinstance(e, (sema.syntax.TpyStrLiteral, sema.syntax.TpyBytesLiteral)):
            sema.syntax.only(e, "value")
            # Where a view is due, too.
            return Literal(e.value, Str() if isinstance(e.value, str) else Bytes())
        variable = self.variable(e)
        if variable is not None:
            found, first = variable
            if first is None:
                return Read(found)
            return Block((self.at(line, ExprStmt(first)),), self.at(line, Read(found)))
        if isinstance(e, sema.syntax.TpyName):
            sema.syntax.only(e, "name")
            place = self.place(e.name, line)
            is_object = isinstance(self.place_type(place, line), ClassType)
            return Borrow(place) if is_object else Read(place)
        if isinstance(e, sema.syntax.TpyFieldAccess):
            field = self.field(e)
            is_object = isinstance(self.typing.place(field), ClassType)
            return Borrow(field) if is_object else Read(field)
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
        if isinstance(e, sema.syntax.TpySubscript):
            return self._element(e, line)
        raise NotSupported(line, sema.syntax.shown(e))

    def _coerced(self, e: sema.syntax.TpyCoerce, value: Value) -> Value:
        """The value of `e.expr` as what `e` makes of it."""
        line = sema.syntax.line_of(e)
        sema.syntax.only(e, "expr", "actual_type", "expected_type", "coercion", "context_kind",
                         "context_msg", "by_step")
        # A view of a text is the analysis' own choice, as for a variable.
        want = sema.body_type(self.code, sema.text_of(e.expected_type) or e.expected_type, line)
        return (self.due if isinstance(want, Ref) else self.into)(value, want, line)

    # ------------------------------------------------------------- operators

    def _unary(self, e: sema.syntax.TpyUnaryOp, line: int | None) -> Value:
        sema.syntax.only(e, "op", "operand", "resolved_unaryop")
        if e.op == "!":
            return _negated(self.truth(e.operand, e))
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
            self._refuse_choice(e)
            return self.truth(e)
        if e.op in _COMPARISONS:
            return self._compare(e)
        return self.arithmetic(e, e.left, e.right, line)

    def _refuse_choice(self, e: sema.syntax.TpyBinOp) -> None:
        """An `and` or `or` as a value gives one of its operands, not whether they are true, so
        each has to be a bool."""
        for x in (e.left, e.right):
            if isinstance(x, sema.syntax.TpyBinOp) and x.op in _LOGIC:
                self._refuse_choice(x)
                continue
            line = sema.syntax.line_of(x)
            t = sema.body_type(self.code, sema.expression_type(self.code, x), line)
            if isinstance(t, Ref):
                raise NotSupported(line, f"an `{_WRITTEN[e.op]}` that gives an object")
            if t != Bool():
                raise NotSupported(line, "the truth of anything but a bool")

    def arithmetic(self, e: sema.syntax.TpyBinOp | sema.syntax.TpyAugAssign,
                   left: sema.syntax.TpyExpr, right: sema.syntax.TpyExpr,
                   line: int | None, held: Value | None = None) -> Value:
        """`left op right`, also where it is written `left op= right`. Python has whole
        numbers of any size: the operation is one on numbers of its result's type, and the
        operands are converted to that. Only `/` of two whole numbers is not: it gives the
        float next to the exact quotient, which the quotient of two floats is not always.
        An operator of any other type is a call of the method that the analysis picked.
        `held`: the value of `left`, where that has been looked up."""
        if e.op not in _ARITHMETIC:
            raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)}")
        def first() -> Value:
            return self.value(left) if held is None else held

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
        args = [self.into(v, t, line) for v, t in zip(values, wants)]
        before: tuple[Stmt, ...] = ()
        # The operator converts, when both operands are there: what the right one prints is out
        # before that fails. A conversion that is written is a part of its operand. Nothing tells
        # the two apart in a start value, which runs no code.
        if (self.decl is not None and args[0] is not values[0]
                and isinstance(args[0], Convert) and args[0].checked
                and not self._goes_unnoticed(args[1])):
            (first_runs, left_again), (then, right_again) = (self._once(v, line) for v in values)
            before = *first_runs, *then
            args = [self.into(v(), t, line) for v, t in zip((left_again, right_again), wants)]
        found = self._arithmetic(_ARITHMETIC[e.op], tuple(args), result, line, sema.never_zero(e))
        return Block(before, self.at(line, found)) if before else found

    def _goes_unnoticed(self, v: Value) -> bool:
        """Whether nobody can tell if `v` runs before or after an `int` becomes a float: it has no
        effect, and if it fails, then as that does. What a call or a block does is not looked
        up."""
        def unnoticed(n: object) -> bool:
            if isinstance(n, Convert):
                return not n.checked or (isinstance(n.type, Float)
                                         and isinstance(self.typing.value(n.value), BigInt))
            return (isinstance(n, (Literal, Logic, Read, Borrow, Place))
                    or isinstance(n, Op) and not n.checks)

        return all(unnoticed(n) for n in walk(v))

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
        given = [v if v is not None else self.value(x, literal)
                 for v, x, literal in zip((left, right), (e.left, e.right), own)]
        # How an object is taken is for the method to say.
        args = tuple(v if isinstance(t, Ref) else self.into(v, t, line)
                     for v, t in zip(given, wants))
        if not all(isinstance(t, (*NUMBERS, Bool)) for t in wants):
            found = self.at(line, self._method(picked, *args, line))
            if found.type != Bool():
                # The analysis takes the comparison for a bool, whatever the method gives.
                raise NotSupported(line, "the truth of anything but a bool")
            return self.at(line, _negated(found)) if picked.negated else found
        return self.at(line, Op(_COMPARISONS[e.op], args, frozenset(), Bool()))

    def _method(self, picked: sema.Picked, left: Value, right: Value, line: int | None) -> Call:
        """An operator as a call of its method. The left operand runs first in any case."""
        if picked.on_left:
            return self._run(picked.method, (left, right), line)
        return self._run(picked.method, (right, left), line, (1, 0))

    def _run(self, method: sema.FunctionInfo, args: Sequence[Value], line: int | None,
             order: tuple[int, ...] | None = None,
             taken: Sequence[Callable[[], sema.Answer]] = ()) -> Call:
        """A call of a method that the program does not write as one. `taken`: of each argument
        behind the object how the method gets one of its own."""
        fid = self.names.use(self._as_given(method, args[0], line), line)
        fn = self.names.index.functions[fid]
        given = [self.due(v, p.type, line, t) for v, p, t in zip(
            args, fn.params, (None, *taken, *[None] * len(args)))]
        given += self._left_out(fid, len(args), line)
        if order is not None:
            order = *order, *range(len(args), len(given))
        return self.at(line, Call(Fixed(fid), (), tuple(given), fn.result, order=order))

    def _as_given(self, method: sema.FunctionInfo, obj: Value, line: int | None
                  ) -> sema.FunctionInfo:
        """The method that the analysis picked, or of a pair the one for a readonly object where
        `obj` is one here: a name is readonly everywhere if it is given a readonly object once."""
        t = self._type(obj, line)
        return (sema.for_readonly(self.code, method) if isinstance(t, Ref) and t.readonly
                else method)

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
        links: list[tuple[Value, tuple[Stmt, ...]]] = []
        left: Value | None = None
        for pair in e.pairs[:-1]:
            own = self._operand_types(pair)
            if left is None:
                left = self._lent(self.value(pair.left, own[0]), line)
            right = self._lent(self.value(pair.right, own[1]), line)
            if self.stays(right):
                links.append((self._compare(pair, left, right), ()))
                # From the source again: a literal may have another type there.
                left = None
                continue
            # The left one runs before the middle does.
            (first, left_again), (then, middle) = self._once(left, line), self._once(right, line)
            links.append((self._compare(pair, left_again(), middle()), (*first, *then)))
            left = middle()
        found = self._compare(e.pairs[-1], left)
        for comparison, before in reversed(links):
            found = self.at(line, Logic(LogicOp.AND, comparison, found))
            if before:
                found = self.at(line, Block(before, found))
        return found

    def _once(self, value: Value, line: int | None) -> tuple[tuple[Stmt, ...], Callable[[], Value]]:
        """A value that is read more than once: what runs before, and what reads it. An object is
        held as a reference."""
        value = self._lent(value, line)
        if self.stays(value):
            return (), lambda: self.at(line, replace(value))
        held = self.hidden_store(value, line)
        return (held,), lambda: self.at(line, Read(held.place))

    def _lent(self, value: Value, line: int | None) -> Value:
        """An object as a reference to it, anything else as it is."""
        t = self._type(value, line)
        return self.due(value, Ref(t), line) if isinstance(t, ClassType) else value

    # -------------------------------------------------------------- elements

    def _element(self, e: sema.syntax.TpySubscript, line: int | None) -> Value:
        """`a[k]`."""
        obj = self._object(e.obj)
        read = sema.element(e).get if obj is not None else None
        if obj is None or read is None:
            raise NotSupported(line, sema.syntax.shown(e))
        return self._run(read, (obj, self.value(e.index)), line, None, [
            lambda: sema.taken(self.code, e, "index", "__getitem__")])

    def set_element(self, e: sema.syntax.TpySubscript, value: Value,
                    taken: Callable[[], sema.Answer]) -> Value:
        """`a[k] = value`, where the value runs first."""
        line = sema.syntax.line_of(e)
        obj = self._object(e.obj)
        write = sema.element(e).set if obj is not None else None
        if obj is None or write is None:
            raise NotSupported(line, "an assignment to an element")
        return self._run(write, (obj, self.value(e.index), value), line, (2, 0, 1), [
            lambda: sema.taken(self.code, e, "index", "__setitem__"), taken])

    def change_element(self, s: sema.syntax.TpyAugAssign, e: sema.syntax.TpySubscript
                       ) -> Iterator[Stmt]:
        """`a[k] op= v`: object and key run once, the key may be taken as two types."""
        line = sema.syntax.line_of(s)
        obj = self._object(e.obj)
        methods = sema.element(e) if obj is not None else None
        if obj is None or methods is None or methods.get is None or methods.set is None:
            raise NotSupported(line, f"{s.op}= on an element")
        before, held = self._once(obj, line)
        yield from before
        written = e.written_index if e.written_index is not None else e.index
        before, key = ((), None) if sema.constant(self.code, written) is not None else \
            self._once(self.value(written), line)
        yield from before

        def index(of: sema.syntax.TpyExpr, want: sema.TpyType | None) -> Value:
            if key is None:
                # One number, which has the type that each method takes.
                return self.value(of, sema.body_type(self.code, want, line))
            return (self._coerced(of, key()) if of is not written
                    and isinstance(of, sema.syntax.TpyCoerce) else key())

        def taken() -> sema.Answer:
            how = sema.taken(self.code, e, "index", "__setitem__")
            # A new one is held here, too, until the second method takes it.
            return sema.Answer.MOVED if how is sema.Answer.NEW else how

        read = self._run(methods.get, (held(), index(e.index, methods.get_key)), line)
        found = self.changed(s, read)
        yield ExprStmt(self._run(methods.set, (
            held(), index(e.setitem_index if e.setitem_index is not None else e.index,
                          methods.set_key), found),
            # The key is read for the value before the method can have it for its own.
            line, (0, 2, 1), [taken]))

    def changed(self, s: sema.syntax.TpyAugAssign, held: Value | None) -> Value:
        """What `x op= v` stores; `held`: the value of `x`, where that has been looked up."""
        line = sema.syntax.line_of(s)
        result = self.at(line, self.arithmetic(s, s.target, s.value, line, held))
        stored = sema.stored_as(s)
        return result if stored is None else self.into(
            result, sema.body_type(self.code, stored, line), line)

    # ----------------------------------------------------------------- calls

    def _call(self, e: sema.Call, line: int | None) -> Value:
        given = sema.converted(e)
        if given is not None:
            want = sema.body_type(self.code, sema.expression_type(self.code, e), line)
            if want == Bool():
                return self.truth(given, e)
            number = sema.constant(self.code, given)
            if number is not None and isinstance(want, Float):
                # At once, not by way of the type that the constructor takes.
                return literal_of(number, want, line)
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
        function = sema.callee(e)
        if function is None:
            sema.refuse_unmovable(self.code, e)
            made = sema.body_type(self.code, sema.expression_type(self.code, e), line)
            assert isinstance(made, Ref) and isinstance(made.target, ClassType)
            return self.new(made.target.id, line)
        if receiver:
            function = self._as_given(function, receiver[0], line)
        fid = self.names.use(function, line)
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
                args.append(self.at(line, self.names.default(fid, first + k, line)))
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

    def new(self, of: ClassId, line: int | None) -> Call:
        """A new object made from nothing: every parameter of the constructor has its default."""
        fid = self.names.constructor(of, line)
        me = self.names.index.functions[fid].params[0]
        return self.at(line, Call(Fixed(fid, True), (), self._left_out(fid, 1, line),
                                  target_of(me.type)))

    def _left_out(self, fid: FuncId, first: int, line: int | None) -> tuple[Value, ...]:
        """The arguments from the parameter with the number `first` on, which nobody gives."""
        return tuple(self.at(line, self.names.default(fid, k, line))
                     for k in range(first, len(self.names.index.functions[fid].params)))

    def stays(self, v: Value) -> bool:
        """Whether `v` is the same whichever part of a comparison reads it: a constant or a
        variable of the function."""
        return isinstance(v, Literal) or isinstance(v, (Read, Borrow)) and (
            isinstance(v.place, Local) or self.names.is_constant(v.place))


def by_name(e: sema.syntax.TpyExpr) -> bool:
    """Whether a name leads to the object through nothing but fields, so that it is the same
    place each time."""
    while isinstance(e, sema.syntax.TpyFieldAccess):
        e = e.obj
    return isinstance(e, sema.syntax.TpyName)


def _negated(v: Value) -> Op:
    return Op(Operation.NOT, (v,), frozenset(), Bool())
