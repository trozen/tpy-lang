"""Expressions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

from tpy_thir import (
    Block, Bool, Call, Fixed, FixedInt, FuncId, FunctionDecl, Global, Index, Literal, Local,
    LocalDecl, LocalKind, Logic, LogicOp, Node, Op, Operation, Place, Read, Store, Type, Typing,
    Value, checks_of,
)

from .. import sema
from ..errors import MissingFact, NotSupported

N = TypeVar("N", bound=Node)

_ARITHMETIC = {"+": Operation.ADD, "-": Operation.SUB, "*": Operation.MUL}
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
        if self.code.function is not None and name in self.code.names:
            return Local(name)
        return Global(self.code.module, None, name)

    def place(self, name: str, line: int | None) -> Place:
        """The same where the variable has a type."""
        found = self.meant(name)
        if self.typing.place(found) is not None:
            return found
        if found in self.untyped or isinstance(found, Local):
            # What binds it is refused, too: a `with`, or a value of another type.
            raise NotSupported(line, f"the variable {name}")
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

    # ---------------------------------------------------------------- values

    def into(self, value: Value, want: Type, line: int | None) -> Value:
        """A value where something of the type `want` is due: the one place that is
        to convert."""
        if self._type(value, line) != want:
            raise NotSupported(line, "a conversion from one type to another")
        return value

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
        value = self.value(e)
        if e.truth_test is not None or self._type(value, line) != Bool():
            raise NotSupported(line, "the truth of anything but a bool")
        return value

    def _value(self, e: sema.syntax.TpyExpr, line: int | None, literal: Type | None) -> Value:
        number = sema.constant(self.code, e)
        if number is not None:
            if literal is None:
                sema.refuse_large(self.code, e)
                literal = sema.number_type(self.code, sema.expression_type(self.code, e), line)
            return Literal(number, literal)
        if isinstance(e, sema.syntax.TpyCoerce):
            sema.syntax.only(e, "expr", "actual_type", "expected_type", "coercion", "context_kind",
                             "context_msg", "by_step")
            return self.into(self.value(e.expr, literal),
                             sema.number_type(self.code, e.expected_type, line), line)
        if isinstance(e, sema.syntax.TpyBoolLiteral):
            return Literal(e.value, Bool())
        if isinstance(e, sema.syntax.TpyName):
            sema.syntax.only(e, "name")
            return Read(self.place(e.name, line))
        if isinstance(e, sema.syntax.TpyUnaryOp):
            return self._unary(e, line)
        if isinstance(e, sema.syntax.TpyBinOp):
            return self._binary(e, line)
        if isinstance(e, sema.syntax.TpyChainedCompare):
            return self._chain(e, line)
        if isinstance(e, sema.syntax.TpyCall):
            return self._call(e, line)
        raise NotSupported(line, sema.syntax.shown(e))

    # ------------------------------------------------------------- operators

    def _unary(self, e: sema.syntax.TpyUnaryOp, line: int | None) -> Value:
        sema.syntax.only(e, "op", "operand", "resolved_unaryop")
        if e.op == "!":
            return Op(Operation.NOT, (self.test(e.operand),), frozenset(), Bool())
        if e.op != "-":
            raise NotSupported(line, f"the operator {e.op}")
        t = self._number(sema.picked_unary(e), e.op, line)
        return self._arithmetic(Operation.NEG, (self.into(self.value(e.operand), t, line),), e,
                                line)

    def _binary(self, e: sema.syntax.TpyBinOp, line: int | None) -> Value:
        if e.op not in (*_LOGIC, *_COMPARISONS, *_ARITHMETIC):
            raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)}")
        sema.syntax.only(e, "left", "op", "right", "resolved_binop")
        if e.op in _LOGIC:
            return Logic(_LOGIC[e.op], self.test(e.left), self.test(e.right))
        if e.op in _COMPARISONS:
            return self._compare(e)
        return self.arithmetic(e, e.left, e.right, line)

    def arithmetic(self, e: sema.syntax.TpyBinOp | sema.syntax.TpyAugAssign,
                   left: sema.syntax.TpyExpr, right: sema.syntax.TpyExpr,
                   line: int | None) -> Value:
        """`left op right`, also where it is written `left op= right`."""
        if e.op not in _ARITHMETIC:
            raise NotSupported(line, f"the operator {_WRITTEN.get(e.op, e.op)}")
        sema.refuse_large(self.code, left, right)
        takes = [self._number(t, e.op, line) for t in sema.picked(e)]
        args = tuple(self.into(self.value(x), t, line) for x, t in zip((left, right), takes))
        return self._arithmetic(_ARITHMETIC[e.op], args, e, line)

    def _number(self, t: sema.TpyType | None, op: str, line: int | None) -> Type:
        """What the method behind an operator takes, where that is a number's own."""
        found = sema.number_type(self.code, t, line)
        if not isinstance(found, FixedInt):
            raise NotSupported(line, f"the operator {op} on anything but numbers")
        return found

    def _arithmetic(self, op: Operation, args: tuple[Value, ...],
                    e: sema.syntax.TpyBinOp | sema.syntax.TpyUnaryOp | sema.syntax.TpyAugAssign,
                    line: int | None) -> Value:
        result = sema.number_type(self.code, sema.result_type(self.code, e), line)
        return Op(op, args, checks_of(op, result), result)

    def _compare(self, e: sema.syntax.TpyBinOp, left: Value | None = None,
                 right: Value | None = None) -> Value:
        """`left`, `right`: the operand where it has run already."""
        line = sema.syntax.line_of(e)
        sema.refuse_large(self.code, e.left, e.right)
        takes = [sema.number_type(self.code, t, line) for t in sema.compared(self.code, e)]
        own = self._operand_types(e)
        args = tuple(
            self.into(v if v is not None else self.value(x, literal), t, line)
            for v, x, literal, t in zip((left, right), (e.left, e.right), own, takes))
        if takes[0] != takes[1]:
            raise NotSupported(line, "a comparison of two types")
        return self.at(line, Op(_COMPARISONS[e.op], args, frozenset(), Bool()))

    def _operand_types(self, e: sema.syntax.TpyBinOp) -> list[Type]:
        line = sema.syntax.line_of(e)
        return [sema.number_type(self.code, t, line) for t in sema.operands(self.code, e)]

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

    def _call(self, e: sema.syntax.TpyCall, line: int | None) -> Value:
        fid = self.names.use(sema.callee(e), line)
        fn = self.names.index.functions[fid]
        args: list[Value] = []
        turns: list[tuple[int, int]] = []
        for k, (p, a) in enumerate(zip(fn.params, sema.arguments(e), strict=True)):
            if a.turn is None:
                args.append(self._default(self.names.codes[fid.module], a.value, p.type, line))
                continue
            turns.append((a.turn, k))
            args.append(self.into(self.value(a.value), p.type, line))
        written = [k for _, k in sorted(turns)]
        order = None
        if written != sorted(written):
            order = *written, *sorted(set(range(len(args))) - set(written))
        return Call(Fixed(fid), (), tuple(args), fn.result, order=order)

    def _default(self, code: sema.Code, e: sema.syntax.TpyExpr, want: Type, line: int | None
                 ) -> Value:
        value = sema.default(code, e)
        if value is None:
            raise NotSupported(line, "a default that is no number and no bool")
        t = sema.number_type(code, sema.expression_type(code, e), line)
        return self.into(self.at(line, Literal(value, t)), want, line)


def _stays(v: Value) -> bool:
    """Whether `v` is the same whichever part of a comparison reads it: a constant or a
    variable of the function."""
    return isinstance(v, Literal) or isinstance(v, Read) and isinstance(v.place, Local)
