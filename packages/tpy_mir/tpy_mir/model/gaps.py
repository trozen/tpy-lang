"""What a pass or an output cannot do yet."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import fields

from tpy_thir import (
    BigInt, Block, Bool, Borrow, Borrowed, Break, Bytes, Call, Char, Choose, ClassId, ClassType,
    Clear, Construct, Continue, Convert, Copy, ExprStmt, Field, FixedInt, Float, ForEach, FuncId,
    FunctionDecl, Global, If, Literal, Local, Logic, Move, Node, Op, Operation, Pointee, Read, Ref,
    Return, Stmt, Store, Str, Type, TypeVar, Unit, Value, While, is_part,
)

# What each is for the user.
WORDS: dict[type[Node], str] = {
    Local: "a variable", Global: "a variable of a module", Field: "an attribute",
    Pointee: "a variable that refers to an object",
    Literal: "a constant", Read: "the value of a variable", Move: "a variable that is given away",
    Borrow: "a reference to an object", Copy: "a copy", Op: "an operator",
    Convert: "a conversion from one type to another", Logic: "an `and` or `or`", Call: "a call",
    Construct: "a new object", Choose: "`a if c else b`", Block: "steps inside an expression",
    Store: "an assignment", Clear: "a `del`", ExprStmt: "an expression on a line of its own",
    If: "an `if`", While: "a `while`", ForEach: "a `for` loop", Break: "a `break`",
    Continue: "a `continue`", Return: "a `return`",
}

# How each operator is written.
SIGNS: dict[Operation, str] = {
    Operation.ADD: "+", Operation.SUB: "-", Operation.MUL: "*", Operation.FLOORDIV: "//",
    Operation.TRUEDIV: "/", Operation.MOD: "%", Operation.POW: "**", Operation.BITAND: "&",
    Operation.BITOR: "|", Operation.BITXOR: "^", Operation.SHL: "<<", Operation.SHR: ">>",
    Operation.NEG: "-", Operation.INVERT: "~", Operation.EQ: "==", Operation.NE: "!=",
    Operation.LT: "<", Operation.LE: "<=", Operation.GT: ">", Operation.GE: ">=",
    Operation.NOT: "not",
}
_NAMES: dict[type[Type], str] = {
    Bool: "bool", Char: "char", Str: "str", Bytes: "bytes", BigInt: "int", Unit: "None",
}


def type_name(t: Type) -> str:
    """As the user writes it."""
    if isinstance(t, FixedInt):
        return f"{'' if t.signed else 'u'}int{t.bits}"
    if isinstance(t, Float):
        return "float" if t.bits == 64 else f"float{t.bits}"
    if isinstance(t, ClassType):
        args = ", ".join(type_name(a) if isinstance(a, Type) else str(a) for a in t.args)
        return f"{t.id.name}[{args}]" if args else t.id.name
    if isinstance(t, (Ref, Borrowed)):
        return f"readonly[{type_name(t.target)}]" if t.readonly else type_name(t.target)
    return t.name if isinstance(t, TypeVar) else _NAMES[type(t)]


class Gap(Exception):
    """The program has something that a pass or an output does not know. An answer that
    is missing is never taken for "nothing".

      `what`: what it is, for the user.
      `node`: the number of the statement or value it is about, if there is one.
      `of`: the class it is about, and the field of it, or None for the class itself.
      `function`, `line`: the same place in the source. `Gathered` fills these three in. There is
          no line for what is about a class, or about a function as a whole: a program does not
          say where these stand.
    """

    def __init__(self, what: str | Node, node: Stmt | Value | None = None) -> None:
        if isinstance(what, Node):
            node = what if isinstance(what, (Stmt, Value)) else node
            what = WORDS[type(what)]
        super().__init__(f"{what} is not supported yet")
        self.what = what
        self.node = node.number if node is not None else None
        self.of: tuple[ClassId, str | None] | None = None
        self.function: FuncId | None = None
        self.line: int | None = None


class Gaps(Exception):
    """All that a pass or an output does not know of a program, in the order it was
    found."""

    def __init__(self, found: Sequence[Gap]) -> None:
        super().__init__("; ".join(map(str, found)))
        self.found = tuple(found)


class Gathered:
    """Gathers the gaps of a program: each `within` is a piece of it that is given up
    at the first, before the next piece is looked at. One that names no place is
    about the statement, if the piece is one.

      `functions`: those that have a gap.
    """

    def __init__(self) -> None:
        self._found: dict[tuple[object, ...], Gap] = {}
        self.functions: dict[FuncId, FunctionDecl] = {}

    @contextmanager
    def within(self, fn: FunctionDecl | None, statement: Stmt | None = None,
               of: tuple[ClassId, str | None] | None = None) -> Iterator[None]:
        """`fn`: None for a piece that is in no function. `of`: the class that it is about, as in
        `Gap`."""
        try:
            yield
        except Gap as e:
            if e.node is None and statement is not None:
                e.node = statement.number
            e.of = e.of or of
            if fn is not None:
                e.function = fn.id
                self.functions[fn.id] = fn
            # A value that stands in two places of a pass is one gap.
            self._found.setdefault((e.function, e.of, e.node, e.what), e)

    def tell(self) -> None:
        """Raises `Gaps` if there are any."""
        if not self._found:
            return
        lines = {id: _lines(fn) for id, fn in self.functions.items()}
        for e in self._found.values():
            if e.function is not None and e.node is not None:
                e.line = lines[e.function].get(e.node)
        raise Gaps(tuple(self._found.values()))


def _lines(fn: FunctionDecl) -> dict[int, int | None]:
    """The line of each statement and value by its number. One that has none stands at
    that of what is around it."""
    found: dict[int, int | None] = {}
    todo: list[tuple[object, int | None]] = [(fn.statements, None)]
    while todo:
        x, line = todo.pop()
        if isinstance(x, tuple):
            todo += [(part, line) for part in x]
        elif is_part(x):
            if isinstance(x, (Stmt, Value)) and x.number is not None:
                line = found[x.number] = fn.lines.get(x.number, line)
            todo += [(getattr(x, f.name), line) for f in fields(x)]
    return found
