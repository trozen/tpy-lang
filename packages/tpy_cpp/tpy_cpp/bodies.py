"""The body of one function."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from enum import Enum

from tpy_mir import SIGNS, BodyId, Gathered, Keep, MirResult, Storage
from tpy_mir import Counter as Counts
from tpy_thir import (
    BigInt, BindingKind, Block, Borrow, Break, Call, Check, ClassType, Continue, Convert, Copy,
    Count, ExprStmt, Field, FixedInt, Float, ForEach, FuncId, FunctionDecl, FunctionKind, Global,
    If, Index, Literal, Local, LocalKind, Logic, LogicOp, Move, Op, ParamDecl, Place, Pointee, Read,
    Ref, Return, Stmt, Store, Type, Typing, Unit, Value, While, expensive_to_copy, gives_constant,
    gives_new, in_new_object, known_step, new_object, target_of, view_can_change, walk,
)
from tpy_thir import Operation as O

from .errors import NotPrinted
from .types import Level, Text, Types, has_suffix, on_its_own, within


_CHECKED = {O.ADD: "add_check", O.SUB: "sub_check", O.MUL: "mul_check", O.NEG: "neg_check"}
# On whole numbers, with and without a look whether the divisor is 0. Without a type, as the
# functions for floats, the C++ function is found by the types of the operands.
_DIVIDED = {O.FLOORDIV: ("div_check", "div_floor"), O.MOD: ("mod_check", "mod_floor")}
_ON_FLOATS = {O.TRUEDIV: "truediv", O.FLOORDIV: "floordiv", O.MOD: "fmod"}
_SIGNS = {O.ADD: ("+", Level.SUM), O.SUB: ("-", Level.SUM), O.MUL: ("*", Level.PRODUCT),
          O.TRUEDIV: ("/", Level.PRODUCT)}
# The operators of the class: these two look for a 0 themselves and round as Python does.
_ON_BIG_INTS = {O.ADD: ("+", Level.SUM), O.SUB: ("-", Level.SUM), O.MUL: ("*", Level.PRODUCT),
                O.FLOORDIV: ("/", Level.PRODUCT), O.MOD: ("%", Level.PRODUCT)}
_COMPARED = {O.EQ: "==", O.NE: "!=", O.LT: "<", O.LE: "<=", O.GT: ">", O.GE: ">="}


# In the C++ text of a native function: the place of an argument, or a brace, which is doubled
# where it stands for itself.
_PART = re.compile(r"\{\{|\}\}|\{([0-9]+|self)\}|[{}]")


class _By(Enum):
    """What the C++ text for an object is.

      `NAME`: the object.
      `POINTER`: a pointer to it.
      `OPTIONAL`: the `std::optional` that holds it.
      `NEW`: what makes it, so it is gone when the statement ends.
    """
    NAME = "name"
    POINTER = "pointer"
    OPTIONAL = "optional"
    NEW = "new"


def indented(lines: Iterable[str]) -> list[str]:
    return [f"    {x}" if x else x for x in lines]


def _ends(statements: Sequence[Stmt]) -> bool:
    """Whether a C++ compiler sees that nothing goes on after these statements."""
    last = statements[-1] if statements else None
    if isinstance(last, If):
        if isinstance(last.cond, Literal):
            return _ends(last.then if last.cond.value else last.orelse)
        return _ends(last.then) and _ends(last.orelse)
    if isinstance(last, While):
        # A `break` of a loop inside it counts, too, which does no harm.
        return (isinstance(last.cond, Literal) and last.cond.value is True
                and not any(isinstance(n, Break) for n in walk(last.body)))
    return isinstance(last, Return)


def _last(v: Value) -> Value:
    """What stands after the steps where `v` is a block."""
    while isinstance(v, Block):
        v = v.value
    return v


def method_name(f: FuncId, cpp_name: Callable[[str], str]) -> str:
    """A special one keeps its name, by which C++ code knows it, too."""
    return f.name if f.name.startswith("__") and f.name.endswith("__") else cpp_name(f.name)


class Worked:
    """Prints values that need no function: constants, and what is worked out of them in one
    expression, by a native function too. `Body` prints everything else a value can be.

      `global_name`: how a variable of a module is written here.
      `types`: how a type is written here, and a constant.
      `with_headers`: the modules that name C++ headers of their own.
    """

    def __init__(self, typing: Typing, global_name: Callable[[Global], str], types: Types,
                 with_headers: Collection[str]) -> None:
        self.typing, self.global_name, self.types = typing, global_name, types
        self.with_headers = with_headers
        # Whether a text is written as `"x"sv`, which C++ has to be told the meaning of.
        self.has_sv = False

    def value(self, v: Value) -> Text:
        if isinstance(v, Literal):
            return self.constant(v, typed=False)
        if isinstance(v, Read) and isinstance(v.place, Global):
            return self.global_name(v.place), Level.PRIMARY
        if isinstance(v, Op):
            return self.operation(v)
        if isinstance(v, Convert):
            return self.conversion(v)
        if isinstance(v, Logic):
            return self.logic(v)
        if isinstance(v, Call):
            return self.native(v)
        raise NotPrinted(v)

    def right(self, v: Value) -> str:
        """The right side of an `and` or `or`."""
        return self.at(v, Level.COMPARISON)

    def at(self, v: Value, level: Level) -> str:
        return within(self.value(v), level)

    def new_of(self, t: Type, given: str) -> Text:
        """A new object of the type."""
        return f"{self.types.text(t)}({given})", Level.MADE

    def constant(self, v: Literal, typed: bool) -> Text:
        self.has_sv |= has_suffix(v, typed)
        return self.types.typed_literal(v) if typed else self.types.literal(v)

    def operation(self, v: Op) -> Text:
        if v.op in _COMPARED:
            a, b = (self.at(x, Level.UNARY) for x in v.args)
            return f"{a} {_COMPARED[v.op]} {b}", Level.COMPARISON
        if v.op is O.NOT:
            return f"!{self.at(v.args[0], Level.UNARY)}", Level.UNARY
        if isinstance(v.type, Float):
            return self.on_floats(v)
        if isinstance(v.type, BigInt):
            return self.on_big_ints(v)
        if v.op in _CHECKED and v.checks == {Check.OVERFLOW}:
            return self.helper(f"{_CHECKED[v.op]}<{self.types.text(v.type)}>", v)
        if v.op in _DIVIDED:
            name = _DIVIDED[v.op][Check.ZERO_DIVISION not in v.checks]
            return self.helper(f"{name}<{self.types.text(v.type)}>", v)
        raise NotPrinted(f"the operator {SIGNS[v.op]} with these checks", v)

    def helper(self, name: str, v: Op) -> Text:
        """A call of a function of the runtime."""
        return f"::tpy::{name}({', '.join(self.at(x, Level.ANY) for x in v.args)})", Level.PRIMARY

    def on_floats(self, v: Op) -> Text:
        """An operation that gives a float. Like any other it writes each operand once: what
        an operand saves is declared where it is written."""
        t = self.typing.value(v.args[0])
        if v.op is O.TRUEDIV and isinstance(t, BigInt):
            return self.helper("truediv", v)
        if v.op is O.TRUEDIV and isinstance(t, FixedInt):
            return self.exact_quotient(v, t)
        if v.op is O.NEG:
            return f"-{self.at(v.args[0], Level.PRIMARY)}", Level.UNARY
        if v.op in _SIGNS and not v.checks:
            # Floats are not added up in another order: the results differ.
            return self.between(v, *_SIGNS[v.op])
        if v.op in _ON_FLOATS:
            return self.helper(_ON_FLOATS[v.op] + ("_f32" if v.type == Float(32) else ""), v)
        raise NotPrinted(f"the operator {SIGNS[v.op]} with these checks", v)

    def on_big_ints(self, v: Op) -> Text:
        if v.op is O.NEG:
            return f"-{self.at(v.args[0], Level.PRIMARY)}", Level.UNARY
        if v.op in _ON_BIG_INTS:
            return self.between(v, *_ON_BIG_INTS[v.op])
        raise NotPrinted(f"the operator {SIGNS[v.op]} on numbers of the type int", v)

    def between(self, v: Op, sign: str, own: Level) -> Text:
        """An operator of C++ between its operands, which are worked out as they stand."""
        a, b = self.at(v.args[0], own), self.at(v.args[1], Level(own + 1))
        return f"{a} {sign} {b}", own

    def exact_quotient(self, v: Op, t: FixedInt) -> Text:
        """The function is there for the two largest types, one for signed numbers."""
        wide = FixedInt(64, t.signed)
        args = [self.at(x, Level.ANY) if t == wide and not isinstance(x, Literal)
                else f"static_cast<{self.types.text(wide)}>({self.at(x, Level.ANY)})"
                for x in v.args]
        return f"::tpy::truediv({', '.join(args)})", Level.PRIMARY

    def conversion(self, v: Convert) -> Text:
        """One of two numbers. A float loses its fraction, as in Python."""
        t = self.typing.value(v.value)
        if isinstance(v.type, BigInt) and isinstance(t, FixedInt):
            return self.new_of(v.type, self.at(v.value, Level.ANY))
        if isinstance(t, BigInt) and isinstance(v.type, FixedInt) and v.checked:
            number = self.at(v.value, Level.PRIMARY)
            return f"{number}.to_fixed_check<{self.types.text(v.type)}>()", Level.PRIMARY
        if isinstance(t, BigInt) and isinstance(v.type, Float) and v.checked:
            # Only a `double` is made of one, which raises OverflowError.
            number = f"static_cast<double>({self.at(v.value, Level.ANY)})"
            return (number if v.type == Float() else
                    f"static_cast<{self.types.text(v.type)}>({number})"), Level.PRIMARY
        if isinstance(t, BigInt) or isinstance(v.type, BigInt):
            raise NotPrinted("this conversion of an int", v)
        name = "static_cast"
        if v.checked:
            name = "::tpy::from_float_check" if isinstance(t, Float) else "::tpy::int_cast_check"
        return f"{name}<{self.types.text(v.type)}>({self.at(v.value, Level.ANY)})", Level.PRIMARY

    def logic(self, v: Logic) -> Text:
        """`&&` inside `||` stands in parentheses, too, or C++ compilers warn."""
        own, sign = (Level.AND, "&&") if v.op is LogicOp.AND else (Level.OR, "||")
        a, level = self.value(v.a)
        a = a if level is own or level >= Level.COMPARISON else f"({a})"
        return f"{a} {sign} {self.right(v.b)}", own

    def native(self, v: Call) -> Text:
        """The C++ of a native function with the arguments in their places. Nothing else in a
        text of its own is looked at: whoever wrote it answers for that."""
        id = v.target.func
        fn = self.typing.index.functions[id]
        binding = fn.native.bindings.get("cpp") if fn.native is not None else None
        called = (binding is not None and binding.kind is BindingKind.FUNCTION
                  and "::" in binding.text)
        if binding is None or not called and binding.kind is not BindingKind.TEMPLATE:
            raise NotPrinted(f"the native function {id.name}", v)
        if id.module in self.with_headers:
            raise NotPrinted(f"{id.name}, whose module names a C++ header,", v)
        level = Level.ANY if called else Level.PRIMARY
        args = [self.argument(v, k, level) for k in range(len(v.args))]
        if called:
            return f"::{binding.text.removeprefix('::')}({', '.join(args)})", Level.PRIMARY
        names = [str(k) for k in range(len(args))]
        if fn.kind is FunctionKind.METHOD:
            names = ["self", *names]
        given = dict(zip(names, args))

        def part(m: re.Match[str]) -> str:
            if m[1] is not None and m[1] in given:
                return given[m[1]]
            if m[0] in ("{{", "}}"):
                return m[0][0]
            raise NotPrinted(f"the C++ text {binding.text!r} of {id.name}", v)

        return _PART.sub(part, binding.text), Level.TEXT

    def argument(self, v: Call, k: int, level: Level) -> str:
        """What a native function is given for the parameter `k`."""
        a = v.args[k]
        if isinstance(a, Literal):
            return within(self.constant(a, typed=True), level)
        return self.at(a, level)


class Body(Worked):
    """Prints the statements of one function.

      `result`: the answers of the analysis for it.
      `function_name`: how a function of a module is written, always in full: C++ looks for
          the name of one that is called where the types of the arguments come from, too.
      `global_name`: how a variable of a module is written here.
      `cpp_name`: how a name of the function itself is, or one that belongs to a class.
      `types`: how a type is written here, and a constant.
      `with_headers`: the modules that name C++ headers of their own.
      `gaps`: takes the statements that have no C++, the next ones are printed.
    """

    def __init__(self, index: Index, fn: FunctionDecl, result: MirResult,
                 function_name: Callable[[FuncId], str], global_name: Callable[[Global], str],
                 cpp_name: Callable[[str], str], types: Types, with_headers: Collection[str],
                 gaps: Gathered) -> None:
        super().__init__(Typing(index, fn), global_name, types, with_headers)
        self.index, self.fn, self.result = index, fn, result
        self.function_name, self.cpp_name = function_name, cpp_name
        self.gaps = gaps
        self.counted: Counter[str] = Counter()
        self.locals = {v.name: v.type for v in fn.locals}
        # The names of the output's own that are given: a number at the end of a name of the
        # program could make one of them again.
        self.taken = {self.given(p.name) for p in fn.params}
        # In C++ `self` has no name of its own.
        method = fn.kind in (FunctionKind.INIT, FunctionKind.METHOD)
        self.me = fn.params[0].name if method else None
        self.given_here = fn.params[1:] if method else fn.params
        self.numbered = {n.number: n for n in walk(fn.statements) if isinstance(n, Value)}
        # The operands that run before the rest, by their number, and how each is kept.
        self.saved: dict[int, str] = {}
        self.keeps: dict[int, Keep] = {}
        # The variables that are declared at a statement or value, by its number.
        self.new: dict[int | None, list[str]] = {}
        # The lists of statements that variables are declared in.
        self.declaring = {slot.body for slot in result.slots.values()}
        # The objects without a name in the source, each with what its name is made of.
        self.nameless = self._nameless()
        self.names: dict[str, str] = {}
        for name, slot in sorted(result.slots.items(), key=lambda x: x[1].position):
            if (slot.static or slot.optional) and not isinstance(self.locals[name], ClassType):
                raise NotPrinted(f"the variable {name}, which is static or starts empty,")
            if slot.in_loop_head:
                continue  # `count` declares it.
            if name in self.nameless and not slot.optional:
                continue  # Declared where it is made, or it has no variable at all.
            self.new.setdefault(slot.at, []).append(name)
        # The references that have one object as long as they are there.
        self.stores = Counter(n.place.name for n in walk(fn.statements)
                              if isinstance(n, Store) and isinstance(n.place, Local))

    def _nameless(self) -> dict[str, str]:
        hidden = {v.name for v in self.fn.locals
                  if v.kind is LocalKind.HIDDEN and isinstance(v.type, ClassType)}
        found: dict[str, str] = {}
        waiting: list[str] = []
        for n in walk(self.fn.statements) if hidden else ():
            if isinstance(n, Store) and isinstance(n.place, Local) and n.place.name in hidden:
                waiting.append(n.place.name)
            elif isinstance(n, Stmt):
                # What a statement is made of comes before it.
                named = isinstance(n, Store) and isinstance(n.place, (Local, Global))
                found |= dict.fromkeys(waiting, self.cpp_name(n.place.name) if named else "s")
                waiting.clear()
        return found

    def name(self, local: str) -> str:
        """A variable or parameter of the function."""
        if local not in self.nameless:
            return self.cpp_name(local)
        if local not in self.names:
            self.names[local] = self.fresh(self.nameless[local])
        return self.names[local]

    def expensive(self, t: Type) -> bool:
        return not isinstance(t, (Ref, ClassType)) and expensive_to_copy(self.index, t)

    def viewed(self, t: Type | None) -> bool:
        """Whether a view of such a value is a C++ type of its own, not a reference."""
        return t is not None and self.expensive(t) and view_can_change(t)

    def params(self) -> list[str]:
        """Each with its type, which says all of how one is passed, whatever the body does with
        it."""
        def given_as(t: Type) -> str:
            if self.expensive(t):
                return self.types.shared(t)
            # One that is handed over stays in its place until the function takes it from there.
            return f"{self.types.text(t)}{'&&' if isinstance(t, ClassType) else ''}"

        return [f"{given_as(p.type)} "
                f"{self.given(p.name) if self.copied(p) else self.cpp_name(p.name)}"
                for p in self.given_here]

    def copied(self, p: ParamDecl) -> bool:
        """Whether the body has a variable of its own for a parameter."""
        return self.expensive(p.type) and self.result.storage[p.name] is Storage.OWN

    def given(self, param: str) -> str:
        return f"__param_{self.cpp_name(param)}"

    def first_values(self) -> dict[str, str]:
        """The fields that a constructor gives their values before its body runs."""
        by_number = {s.number: s for s in self.fn.statements}
        out = {}
        for number in self.result.leading or ():
            s = by_number[number]
            assert isinstance(s, Store) and isinstance(s.place, Field)
            with self.gaps.within(self.fn, s):
                out[self.cpp_name(s.place.name)] = within(
                    self.used_up(self.answered(s.value)), Level.ANY)
        return out

    def lines(self) -> list[str]:
        lines = []
        for p in self.fn.params:
            if self.copied(p):
                # From a view C++ makes its own only where that is said.
                start = (f"{{{self.given(p.name)}}}" if self.viewed(p.type)
                         else f" = {self.given(p.name)}")
                lines.append(f"{self.types.text(p.type)} {self.cpp_name(p.name)}{start};")
        done = self.result.leading or ()
        lines += self.body(s for s in self.fn.statements if s.number not in done)
        # The analysis has made sure that no way leads to the end without a result.
        if not isinstance(self.fn.result, Unit) and not _ends(self.fn.statements):
            lines.append("__builtin_unreachable();")
        return lines

    def fresh(self, name: str) -> str:
        """A name of the output's own: none of the program starts so."""
        while True:
            found = f"__{name}{self.counted[name]}"
            self.counted[name] += 1
            if found not in self.taken:
                self.taken.add(found)
                return found

    # ------------------------------------------------------------ statements

    def body(self, statements: Iterable[Stmt]) -> list[str]:
        """The statements of one list, and before each the variables declared at it."""
        out: list[str] = []
        for s in statements:
            with self.gaps.within(self.fn, s):
                if isinstance(s, Store):
                    out += self.store(s)
                else:
                    out += self.declarations(s.number) + self.statement(s)
        return out

    def declarations(self, number: int | None) -> list[str]:
        """Of the variables that are declared at a statement or value."""
        return [f"{self.declared(n)};" for n in self.new.get(number, ())]

    def declared(self, name: str) -> str:
        t, slot = self.locals[name], self.result.slots[name]
        if isinstance(t, Ref):
            how = self.types.text(t) if self.is_bound(name) else self.types.pointer(t)
        else:
            how = self.types.shared(t) if self.looks(name, t) else self.types.text(t)
        if slot.optional:
            how = f"std::optional<{how}>"
        return f"{'static ' if slot.static else ''}{how} {self.name(name)}"

    def is_bound(self, name: str) -> bool:
        """Whether a reference is one in C++, too, which cannot be pointed elsewhere."""
        return self.stores[name] == 1 and self.result.slots[name].starts

    def looks(self, name: str, t: Type) -> bool:
        """Whether a variable of the function looks at what another one holds."""
        return self.expensive(t) and self.result.storage[name] is Storage.VIEW

    def store(self, s: Store) -> list[str]:
        assert s.number is not None
        new = self.new.get(s.number, [])
        name = s.place.name if isinstance(s.place, Local) else None
        if name in new and self.result.slots[name].starts:
            turn = new.index(name)
            before, after = ([f"{self.declared(n)};" for n in names]
                             for names in (new[:turn], new[turn + 1:]))
            before += self.ahead(s.number)
            t = self.locals[name]
            text = (self.reference(s.value, not self.is_bound(name)) if isinstance(t, Ref) else
                    self.unit(s.value, s.number) if self.looks(name, t) else
                    self.unit(self.answered(s.value), s.number, own=True))
            return [*before, f"{self.declared(name)} = {text};", *after]
        before = [*self.declarations(s.number), *self.ahead(s.number)]
        looks = isinstance(s.place, Local) and self.looks(s.place.name, self.typing.place(s.place))
        if isinstance(self.typing.place(s.place), Ref):
            return [*before, f"{self.place(s.place, s)} = {self.reference(s.value, True)};"]
        if name in self.locals and self.result.slots[name].optional:
            return [*before, f"{self.filled(s)};"]

        def write() -> str:
            place = self.place(s.place, s)
            value = self.value(s.value) if looks else self.used_up(self.answered(s.value))
            return f"{place} = {within(value, Level.ANY)}"

        return [*before, *self.simple(s.number, write)]

    def ahead(self, key: int) -> list[str]:
        """What stands in the list of statements before the one that has the number `key`. Steps
        inside a value are no place for it: C++ would copy an object that they give a reference
        to, and what a view looks at would end with them."""
        return self.saves(key) if self.result.saves[key].in_body else []

    def made(self, v: Value, s: Store) -> str:
        """The variable of an object without a name that is lent as `v`."""
        assert isinstance(s.place, Local) and v.number is not None and s.number is not None
        line = f"{self.declared(s.place.name)} = {self.unit(s.value, s.number, own=True)};"
        self.saved[v.number] = self.name(s.place.name)
        return line

    def filled(self, s: Store) -> str:
        """Makes an object in the place that is there for it. That gives the place."""
        assert isinstance(s.place, Local) and s.number is not None
        value = self.unit(s.value, s.number, own=True)
        return f"::tpy::slot_write({self.name(s.place.name)}, {value})"

    def statement(self, s: Stmt) -> list[str]:
        assert s.number is not None
        if isinstance(s, (ExprStmt, Return)) and isinstance(s.value, Block):
            return self.steps(s, s.value)
        if isinstance(s, (ExprStmt, Return)) and s.value is not None:
            v = s.value
            return [*self.ahead(s.number), *self.simple(
                s.number, lambda: (self.alone(v) if isinstance(s, ExprStmt) else
                                   f"return {self.returned(v)}"))]
        if isinstance(s, Return):
            return ["return;"]
        if isinstance(s, If):
            return self.choice(s)
        if isinstance(s, While):
            return [f"while ({self.condition(s)}) {{",
                    *self.inside(s.body), "}"]
        if isinstance(s, ForEach) and isinstance(s.source, Count):
            return self.count(s, s.source)
        if isinstance(s, Break):
            return ["break;"]
        if isinstance(s, Continue):
            return ["continue;"]
        raise NotPrinted(s)

    def steps(self, s: ExprStmt | Return, b: Block) -> list[str]:
        """A statement whose whole value is a block: the steps, and last the same statement with
        what stands after them. In braces where a variable of the block is declared."""
        assert b.number is not None
        nothing = isinstance(b.value, Literal) and b.value.value is None
        last = () if nothing else (replace(s, value=b.value, number=b.value.number),)
        lines = self.body((*b.body, *last))
        if nothing and isinstance(s, Return):
            lines.append("return;")
        return ["{", *indented(lines), "}"] if BodyId(b.number) in self.declaring else lines

    def count(self, s: ForEach, c: Count) -> list[str]:
        """What the loop counts by runs once, before it: what is no constant is kept in a
        variable. So is a literal that each round needs and that is expensive to make each time."""
        assert s.number is not None
        number, step = self.typing.locals[s.local.name], known_step(c)
        t, expensive = self.types.text(number), self.expensive(number)
        out: list[str] = []

        def named(v: Value) -> bool:
            return isinstance(v, Read) and gives_constant(self.index, v)

        def once(name: str, v: Value, literal: bool) -> Text:
            assert v.number is not None
            constant = literal or named(v)
            kept = "" if constant else self.fresh(name)
            # The body is printed even where this has no C++, as after a condition.
            with self.gaps.within(self.fn, s):
                if constant:
                    return self.unit_text(v, v.number)
                text = self.unit_text(self.answered(v), v.number, own=True)
                out.append(f"{t} {kept} = {text[0]};")
            return kept, Level.PRIMARY

        start = once("start", c.start, isinstance(c.start, Literal))
        stop = once("stop", c.stop, isinstance(c.stop, Literal) and not expensive)
        by = once("step", c.step, step in (1, -1) or step is not None and not expensive)[0]
        if step is None:
            out.append(f"::tpy::range_check_step_nonzero<{t}>({by});")

        i, first = self.cpp_name(s.local.name), []
        if self.result.counter[s.number] is Counts.SEPARATE:
            own = (s.local.name in self.locals
                   and self.result.slots[s.local.name].at == s.number
                   and self.result.slots[s.local.name].in_loop_head)
            counter = self.fresh("i")
            first, i = [f"{f'{t} ' if own else ''}{i} = {counter};"], counter
        moved = expensive and not isinstance(c.start, Literal) and not named(c.start)
        begin = f"std::move({start[0]})" if moved else start[0]
        less, more = (f"{i} {sign} {within(stop, Level.UNARY)}" for sign in "<>")
        goes_on = (f"{by} > 0 ? {less} : {more}" if step is None else more if step < 0 else less)
        # An `int` has no last number that the next one could pass.
        further = (f"{i} += {by}" if isinstance(number, BigInt)
                   else f"{i} = ::tpy::range_step({i}, {by})")
        goes_by = {1: f"++{i}", -1: f"--{i}"}.get(step or 0, further)
        return [*out, f"for ({t} {i} = {begin}; {goes_on}; {goes_by}) {{",
                *indented(first), *self.inside(s.body), "}"]

    def alone(self, v: Value) -> str:
        """`v` as a statement of its own. C++ compilers warn where nothing takes a value,
        but not after a call."""
        if isinstance(v, Call) and self.index.functions[v.target.func].native is not None:
            text = self.native(v)[0]
            return text if isinstance(v.type, Unit) else f"(void)({text})"
        if isinstance(v, Call) and v.target.new:
            return f"(void){on_its_own(self.value(v))}"
        if isinstance(v, Call) or isinstance(self.typing.value(v), Unit):
            return self.at(v, Level.ANY)
        return f"(void){self.at(v, Level.PRIMARY)}"

    def returned(self, v: Value) -> str:
        """C++ itself moves a variable of the function out that is returned by its name."""
        if isinstance(v, Move) and isinstance(v.place, Local):
            text, by = self.object(v.place)
            if by is _By.NAME:
                return text
        if self.given_up(self.answered(v)) and isinstance(v, Read) and isinstance(v.place, Local):
            return self.name(v.place.name)
        return self.owned(v)

    def choice(self, s: If) -> list[str]:
        """An `else` with nothing in it but another `if` goes on with that one."""
        out = [f"if ({self.condition(s)}) {{",
               *self.inside(s.then)]
        while s.orelse:
            if (len(s.orelse) > 1 or not isinstance(s.orelse[0], If)
                    or s.orelse[0].number in self.new):
                out += ["} else {", *self.inside(s.orelse)]
                break
            s = s.orelse[0]
            out += [f"}} else if ({self.condition(s)}) {{",
                    *self.inside(s.then)]
        return [*out, "}"]

    def inside(self, statements: Iterable[Stmt]) -> list[str]:
        return indented(self.body(statements))

    def simple(self, key: int, write: Callable[[], str]) -> list[str]:
        """A statement: what runs first stands before it. `write`: the rest, which names that."""
        first = self.saves(key)
        line = f"{write()};"
        return ["{", *indented((*first, line)), "}"] if first else [line]

    def condition(self, s: If | While) -> str:
        """The statements that follow are printed even where the condition has no C++, so
        that all that has none is told in the same run."""
        assert s.cond.number is not None
        with self.gaps.within(self.fn, s):
            return self.unit(s.cond, s.cond.number)
        return ""

    # ---------------------------------------------------------------- values

    def saves(self, key: int) -> list[str]:
        """The operands of a unit that run before the rest of it, each in a variable."""
        out: list[str] = []
        for number, keep in self.result.saves[key].operands:
            if number in self.saved:
                continue  # They stand before the statement.
            v = self.numbered[number]
            made = new_object(v)
            if made is not None and keep is Keep.OBJECT:
                out.append(self.made(v, made))
                continue
            t = self.typing.value(v)
            assert t is not None
            looks = keep is Keep.VIEW
            if looks is not self.is_view(v) or isinstance(t, Ref) is not (keep is Keep.REF):
                raise NotPrinted("a value that runs early and is no copy", v)
            self.keeps[number] = keep
            how, text = ((self.types.shared(t), self.at(v, Level.ANY)) if looks else
                         (self.types.text(t), self.owned(v)))
            self.saved[number] = self.fresh("s")
            out.append(f"{how} {self.saved[number]} = {text};")
        return out

    def unit_text(self, v: Value, key: int, own: bool = False) -> Text:
        """`own`: where something new is made of it."""
        # The operands that run first have their names before the rest is written.
        first = self.saves(key)
        # A view of one of these may not leave the steps that they are part of.
        text = self.owned_text(v) if own or first else self.value(v)
        return self.grouped(first, text)

    def unit(self, v: Value, key: int, level: Level = Level.ANY, own: bool = False) -> str:
        return within(self.unit_text(v, key, own), level)

    def owned(self, v: Value) -> str:
        """`v` where a new object is made of it."""
        return within(self.owned_text(v), Level.ANY)

    def owned_text(self, v: Value) -> Text:
        text, t = self.used_up(v), self.typing.value(v)
        return text if self.holds(v) or t is None else self.new_of(t, within(text, Level.ANY))

    def used_up(self, v: Value) -> Text:
        """`v` where its value goes into something new. What is saved is needed for that alone."""
        text, t = self.value(v), self.typing.value(v)
        if t is not None and self.expensive(t) and (
                v.number in self.saved and not self.is_view(v) or self.given_up(v)):
            return f"std::move({text[0]})", Level.PRIMARY
        return text

    def answered(self, v: Value) -> Value:
        """`v`, whose value a store, `return` or loop takes. Without an answer whether it may take
        that over this is an error, not a copy that nobody notices."""
        last = _last(v)
        t = self.typing.value(last)
        if isinstance(last, Read) and t is not None and self.expensive(t):
            assert last.number is not None
            self.result.moves[last.number]
        return v

    def given_up(self, v: Value) -> bool:
        """Whether whoever takes the value takes over what the variable or field has."""
        return (isinstance(v, Read) and v.number is not None and v.number in self.result.moves
                and self.result.moves[v.number])

    def stays_there(self, v: Read) -> bool:
        """Whether its place still needs the value where something new is made of it."""
        t = self.typing.value(v)
        if t is None or not self.expensive(t):
            return False
        assert v.number is not None
        if v.number in self.keeps:
            return self.keeps[v.number] is Keep.OWN
        if v.number in self.result.moves:
            return not self.result.moves[v.number]
        # Nobody has asked about a value that is only lent. C++ would still move it out, as into a
        # native function that takes it by value, so it stays where something may read it at the end.
        return self.read_later(v.place)

    def read_later(self, p: Place) -> bool:
        """Whether something runs where the object without a name ends that this is a part of."""
        if not in_new_object(p):
            return False
        while isinstance(p, Field):
            p = p.place
        assert isinstance(p, Pointee)
        return bool(self.index.run_at_end(target_of(self.typing.value(p.value))))

    def is_view(self, v: Value) -> bool:
        """Whether it is a view of a constant: also where steps give it, nothing ends with them."""
        return self.viewed(self.typing.value(v)) and gives_constant(self.index, v)

    def holds(self, v: Value) -> bool:
        """Whether C++ makes a new object of what is written for `v` without a word. It does
        not of a view, which a native function may give, too."""
        if self.is_view(v):
            return False
        if v.number in self.saved or not self.viewed(self.typing.value(v)):
            return True
        if isinstance(v, Literal):
            # Bytes are written as a view, and so is a text with the suffix.
            return isinstance(v.value, str) and not has_suffix(v, typed=False)
        if isinstance(v, Read):
            p = v.place
            return not (isinstance(p, Local) and self.result.storage[p.name] is Storage.VIEW)
        if isinstance(v, Call):
            return gives_new(self.index, v)
        return isinstance(v, Block)

    @staticmethod
    def grouped(first: Sequence[str], last: Text) -> Text:
        """Steps and then a value, as one value."""
        return (f"({{ {' '.join(first)} {on_its_own(last)}; }})", Level.PRIMARY) if first else last

    def value(self, v: Value) -> Text:
        t = self.typing.value(v)
        if isinstance(t, Ref):
            return self.lent(v, t.readonly)
        if v.number in self.saved:
            saved = self.saved[v.number]
            return f"std::move({saved})" if isinstance(t, ClassType) else saved, Level.PRIMARY
        if isinstance(v, Move) and isinstance(t, ClassType):
            return f"std::move({self.whole(self.object(v.place))[0]})", Level.PRIMARY
        if isinstance(v, Copy) and t is not None:
            found = self.referred(v.value)
            text = self.whole(found)[0]
            # Out of a part of what has no name C++ would move what it holds.
            return self.new_of(t, f"::tpy::as_lvalue({text})" if found[1] is _By.NEW else text)
        if isinstance(v, Read):
            return self.place(v.place, v), Level.PRIMARY
        if isinstance(v, Call):
            return self.call(v)
        if isinstance(v, Block):
            assert v.value.number is not None
            steps = self.body(v.body)
            first = self.saves(v.value.number)
            return self.grouped([*steps, *self.declarations(v.value.number), *first],
                                self.value(v.value) if self.is_view(v) else
                                self.owned_text(v.value))
        return super().value(v)

    def right(self, v: Value) -> str:
        assert v.number is not None
        return self.unit(v, v.number, Level.COMPARISON)

    # --------------------------------------------------------------- objects

    def object(self, p: Place) -> tuple[str, _By]:
        """The C++ of the object that is in a place."""
        if isinstance(p, Pointee):
            return self.referred(p.value)
        if isinstance(p, Field):
            of = self.object(p.place)
            return self.member(of, self.cpp_name(p.name)), of[1] if of[1] is _By.NEW else _By.NAME
        if not isinstance(p, Local):
            raise NotPrinted(p)
        kept = p.name in self.locals and self.result.slots[p.name].optional
        return self.name(p.name), _By.OPTIONAL if kept else _By.NAME

    def referred(self, v: Value) -> tuple[str, _By]:
        """The C++ of the object that the reference `v` refers to."""
        if v.number in self.saved:
            return self.saved[v.number], _By.NAME
        if isinstance(v, Borrow):
            return self.object(v.place)
        if isinstance(v, Read) and isinstance(v.place, Global):
            return self.place(v.place, v), _By.POINTER
        if isinstance(v, Read) and isinstance(v.place, Local):
            name = v.place.name
            if name == self.me:
                return "this", _By.POINTER
            pointer = name in self.locals and not self.is_bound(name)
            return self.place(v.place, v), _By.POINTER if pointer else _By.NAME
        made = new_object(v)
        if made is not None and isinstance(made.place, Local):
            assert made.number is not None
            if self.result.slots[made.place.name].optional:
                return self.filled(made), _By.OPTIONAL
            return self.unit(made.value, made.number, Level.PRIMARY), _By.NEW
        if isinstance(v, Call):
            return self.call(v)[0], _By.NAME
        if isinstance(v, Block):
            # C++ copies the object that such steps give a reference to. Only a macro has steps
            # before an object: those of a chained comparison stand before a `bool`.
            raise NotPrinted("a macro call that runs statements and then gives an object", v)
        raise TypeError(f"nothing says how this refers to an object: {v!r}")

    @staticmethod
    def whole(of: tuple[str, _By]) -> Text:
        """The object itself."""
        text, by = of
        return ((f"*{text}", Level.UNARY) if by in (_By.POINTER, _By.OPTIONAL)
                else (text, Level.PRIMARY))

    def lent(self, v: Value, readonly: bool) -> Text:
        """The object that `v` refers to, where C++ takes a reference to it. A new one is
        something that C++ lends for reading only. `readonly`: that is all it is lent for."""
        found = self.referred(v)
        if found[1] is _By.NEW and not readonly:
            return f"::tpy::as_mut_lvalue({found[0]})", Level.PRIMARY
        return self.whole(found)

    def reference(self, v: Value, pointer: bool) -> str:
        """What a variable that refers to an object is given."""
        text, by = found = self.referred(v)
        if by is _By.NEW:
            raise ValueError(f"the object ends with the statement that gives it a name: {v!r}")
        if not pointer:
            return self.whole(found)[0]
        return text if by is _By.POINTER else f"&{self.whole(found)[0]}"

    def member(self, of: tuple[str, _By], name: str) -> str:
        """`name`: as it is in C++."""
        text, by = of
        dot = "->" if by in (_By.POINTER, _By.OPTIONAL) else "."
        return f"{text}{dot}{name}"

    def place(self, p: Place, at: Read | Store) -> str:
        if isinstance(p, Local):
            if p.name in self.locals:
                # One that is not declared is an error here, not in the C++.
                self.result.slots[p.name]
            return self.name(p.name)
        if isinstance(p, Global):
            return self.global_name(p)
        if isinstance(p, Field):
            text, by = self.object(p.place)
            if by is _By.NEW and (isinstance(at, Store) or self.stays_there(at)):
                # C++ stores nothing to a part of what has no name, and would move out of it what
                # the end of the object may still read.
                text, by = f"::tpy::as_mut_lvalue({text})", _By.NAME
            return self.member((text, by), self.cpp_name(p.name))
        raise NotPrinted(p, at)

    def call(self, v: Call) -> Text:
        fn = self.index.functions[v.target.func]
        if fn.native is not None:
            text = self.native(v)
            return (f"(void)({text[0]})", Level.UNARY) if isinstance(v.type, Unit) else text
        first, level = int(fn.kind in (FunctionKind.INIT, FunctionKind.METHOD)), Level.PRIMARY
        if fn.kind is FunctionKind.INIT:
            if not v.target.new:
                raise NotPrinted("a call of __init__", v)
            called, level = self.types.text(v.type), Level.MADE
        elif first:
            called = self.member(self.referred(v.args[0]), method_name(fn.id, self.cpp_name))
        else:
            called = self.function_name(fn.id)
        given = v.args if v.target.new else v.args[first:]
        args = ", ".join(within(
            self.lent(a, p.type.readonly) if isinstance(p.type, Ref) else self.value(a), Level.ANY)
            for a, p in zip(given, fn.params[first:], strict=True))
        return f"{called}({args})", level

    def argument(self, v: Call, k: int, level: Level) -> str:
        a, text = v.args[k], super().argument(v, k, level)
        if isinstance(a, Literal) or a.number is None or a.number not in self.result.moves:
            return text
        if self.result.moves[a.number]:
            return f"std::move({text})" if isinstance(a, Read) else text
        if a.number in self.saved:
            return within(self.used_up(a), level)
        if isinstance(a, Read):
            return text
        # C++ takes over what has no name, whoever still needs it.
        t = self.typing.value(a)
        if t is None or not self.viewed(t):
            raise NotPrinted("a value that is only lent to what may take it over", a)
        return f"{self.types.shared(t)}{{{text}}}"
