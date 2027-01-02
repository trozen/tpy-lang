"""The text form of THIR, for people to read and for tests to compare.

    module main
    fn area(w: i32, h: i32) -> i32
      if lt(read w, 0:i32):bool { return 0:i32 }
      return add[overflow](mul[overflow](read w, read h):i32, 1:i32):i32

`&T` is a Ref, `*x` what x refers to, `op[check]`, `lit:type`, `@name` a global,
`#4` the number of the value or statement after it. A body is indented, or
stands in braces when it is short or inside a value; there `;` ends a statement.
What follows from the rest is left out: the type of a call when it is the one
its function declares, a name's module and signature when no other name looks
the same. `f#2` is the overload of `f` with that number. `$` is put
before what would be taken for something else: a type parameter named like a
built-in type, and the number of a parameter whose name does not say which.

It leaves nothing out but one thing: programs that differ have different texts. Whether a
function may be interrupted is told of a `__del__` only, as nobody asks it of another one. A
program the checker refuses can be written too, for a look at what is wrong.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from ..model.decls import (
    AnyPath, Argument, Binding, BuiltinDecl, ClassDecl, Effects, FunctionDecl, LocalDecl,
    Path, Program, ProtocolDecl, Result, Step, TypeParam,
)
from ..model.nodes import (
    Block, Body, Borrow, Break, Call, Choose, Clear, Construct, Continue, Convert, Copy, ExprStmt,
    Field, Fixed, ForEach, FuncId, Global, If, Literal, Local, Logic, Node, Op, Place, Pointee,
    Move, Read, Return, Stmt, Store, Value, Walk, While,
)
from ..model.types import ClassId, Type
from .names import (
    NATIVE_FLAGS, NOTHING, VALUE_WORDS, bracket, fail_text, float_text, int_text, known,
    overload_text, owned, quote, type_param_text, type_text, usual_kind,
    usual_local_kind,
)

WIDTH = 100
COMPOUND = (If, While, ForEach)


class _TooLong(Exception):
    """What is tried on one line needs more."""


class _Writer:
    def __init__(self, program: Program | None, fn: FunctionDecl | None) -> None:
        self.program = program or NOTHING
        self.known = known(self.program)
        self.names, self.index = self.known.names, self.known.index
        # How much more fits on the one line that is tried; None: no limit.
        self.room: int | None = None
        self.enter(fn)

    def enter(self, fn: FunctionDecl | None) -> None:
        self.scope = self.known.scope(fn)

    def one_line(self, pad: str, write: Callable[[], str]) -> str | None:
        """What `write` gives, when it fits on a line. It is given up as soon as
        it cannot fit: tried to its end at every level, what lies deep inside
        would be written over and over."""
        if self.room is not None:
            return write()  # a part of a line that is being tried
        self.room = WIDTH - len(pad)
        try:
            line = write()
        except _TooLong:
            return None
        finally:
            self.room = None
        return line if len(pad) + len(line) <= WIDTH else None

    def write_one(self) -> None:
        """Called for every node, each of which takes at least a character."""
        if self.room is not None:
            self.room -= 1
            if self.room < 0:
                raise _TooLong

    def type(self, t: Type | int) -> str:
        return type_text(t, self.names)

    # -------------------------------------------------------- declarations

    def write_program(self) -> str:
        p = self.program
        out = [f"program {p.entry}"]
        for m in p.modules:
            code = f" runs {self.names.func(m.code)}" if m.code is not None else ""
            out.append(f"  module {m.name}{code}")
        module: str | None = None

        def section(name: str) -> None:
            nonlocal module
            if name != module:
                out.extend(["", f"module {name}"])
                module = name

        for b in p.builtins:
            section(b.id.module)
            out.extend(self.builtin(b))
        for c in p.classes:
            section(c.id.module)
            out.extend(self.cls(c))
        for q in p.protocols:
            section(q.id.module)
            out.append(self.protocol(q))
        for g in p.globals:
            section(g.place.module)
            out.append(f"global {'final ' if g.final else ''}{owned(g.place.owner, g.place.name)}"
                       f": {self.type(g.type)}{self.starts(g.value)}")
            out.extend(self.bindings(g.bindings))
        for f in p.functions:
            section(f.id.module)
            text = self.function(f)
            if len(text) > 1 and not out[-1].startswith("module"):
                out.append("")
            out.extend(text)
        return "\n".join(out) + "\n"

    def type_params(self, params: Iterable[TypeParam]) -> str:
        return bracket(type_param_text(p, self.names) for p in params)

    def builtin(self, b: BuiltinDecl) -> list[str]:
        return [f"builtin {b.id.name} = {self.type(b.type)}", *self.bindings(b.bindings)]

    def cls(self, c: ClassDecl) -> list[str]:
        native = c.native
        words = [f"class {c.id.name}{self.type_params(c.type_params)}"]
        words += ["value"] if c.value else []
        words += [f"copyable{bracket(c.copyable)}"] if c.copyable is not None else []
        if native is not None:
            words += ["native", *(n for n in NATIVE_FLAGS if getattr(native, n))]
            words += [f"like {self.type(native.like)}"] if native.like is not None else []
        out = [" ".join(words)]
        out += [f"  home {c.home}"] if c.home is not None else []
        out += [f"  field {v.name}: {self.type(v.type)}"
                f"{self.starts(v.default)}"
                for v in c.known_fields]
        return out + (self.bindings(native.bindings) if native is not None else [])

    def starts(self, value: Value | None) -> str:
        return f" = {self.value(value)}" if value is not None else ""

    def protocol(self, p: ProtocolDecl) -> str:
        extends = f" extends {', '.join(map(self.type, p.extends))}" if p.extends else ""
        return f"protocol {p.id.name}{self.type_params(p.type_params)}{extends}"

    def bindings(self, bs: Mapping[str, Binding]) -> list[str]:
        return [f"  bind {out} {b.kind.value} {quote(b.text)}" for out, b in sorted(bs.items())]

    def local(self, v: LocalDecl) -> str:
        kind = "" if v.kind is usual_local_kind(v.name) else f"{v.kind.value} "
        return f"{kind}{v.name}: {self.type(v.type)}"

    def function(self, f: FunctionDecl) -> list[str]:
        self.enter(f)
        native = f.native
        word = "native" if native is not None else "declare" if f.body is None else "fn"
        params = ", ".join(f"{'owned ' if p.owned else ''}{p.name}: {self.type(p.type)}"
                           f"{self.starts(p.default)}" for p in f.params)
        out = [f"{word} {overload_text(f.id)}{self.type_params(f.type_params)}({params})"
               f" -> {self.type(f.result)}"]
        if f.kind is not usual_kind(f.id):
            out.append(f"  kind {f.kind.value}")
        if f.noalloc:
            out.append("  noalloc")
        if f.may_interrupt and self.index.is_end(f.id):
            out.append("  may_interrupt")
        if native is not None:
            if native.effects != Effects():
                out.append("  effects " + "; ".join(self.effects(native.effects)))
            if native.adopts:
                out.append("  adopts " + ", ".join(map(self.scope.param, sorted(native.adopts))))
            out += self.bindings(native.bindings)
        if f.locals:
            out.append("  locals " + ", ".join(map(self.local, f.locals)))
        for s in f.statements:
            out.extend(self.stmt(s, "  ", False))
        if f.lines:
            out.append("  lines " + ", ".join(_ranges(f.lines)))
        return out

    def effects(self, e: Effects) -> list[str]:
        out = ["known" if e.known else "unknown"]
        out += sorted(f"reads {self.path(p)}" for p in e.reads)
        out += sorted(f"{c.value} {self.path(p)}" for p, c in e.writes)
        out += sorted(f"keeps {self.path(a)} <- {self.path(b)}" for a, b in e.keeps)
        out += sorted(f"result_from {self.path(p)}" for p in e.result_from)
        out += ["output"] if e.output else []
        return out + sorted(f"fails {fail_text(f)}" for f in e.fails)

    def path(self, p: Path | AnyPath) -> str:
        if isinstance(p, AnyPath):
            return f"any {self.names.cls(p.owner)}{self.step(p.step)}"
        if isinstance(p.root, Result):
            root = "result"
        elif isinstance(p.root, Global):
            root = f"@{self.names.glob(p.root)}"
            root = f"({root})" if p.steps else root
        else:
            root = self.scope.param(p.root)
        return root + "".join(map(self.step, p.steps))

    def step(self, s: Step) -> str:
        if isinstance(s, str):
            return f".{s}"
        if isinstance(s.index, Argument):
            return f"[{self.scope.param(s.index.number)}]"
        return f"[{'*' if s.index is None else s.index}]"

    # ---------------------------------------------------------- statements

    def body(self, head: str, body: Body, pad: str, braces: bool,
             loop: bool = False) -> list[str]:
        """`head` and the statements it decides about; those of a loop always
        have lines of their own."""
        if not body:
            return [f"{pad}{head} {{ }}"]
        if len(body) == 1 and not loop and "\n" not in head and not isinstance(body[0], COMPOUND):
            line = self.one_line(pad, lambda: f"{head} {{ {self.simple(body[0], pad)} }}")
            if line is not None:
                return [pad + line]
        inner = [x for s in body for x in self.stmt(s, pad + "  ", braces)]
        if braces:
            return [f"{pad}{head} {{", *inner, f"{pad}}}"]
        return [f"{pad}{head}", *inner]

    def stmt(self, s: Stmt, pad: str, braces: bool) -> list[str]:
        n = _number(s)
        if isinstance(s, If):
            out = self.body(f"{n}if {self.value(s.cond, pad)}", s.then, pad, braces)
            if len(s.orelse) == 1 and isinstance(s.orelse[0], If):
                first, *rest = self.stmt(s.orelse[0], pad, braces)
                out += [f"{pad}else {first[len(pad):]}", *rest]
            elif s.orelse:
                out += self.body("else", s.orelse, pad, braces)
            return out
        if isinstance(s, While):
            return self.body(f"{n}while {self.value(s.cond, pad)}", s.body, pad, braces, True)
        if isinstance(s, ForEach):
            src = s.source
            if isinstance(src, Walk):
                by = ", ".join(
                    f"{self.names.func(id)}{self.type_args(id, args)}"
                    for id, args in ((src.iter, src.iter_args), (src.next, src.next_args)))
                text = (f"in walk {'direct ' * src.direct}{self.value(src.value, pad)} by {by} "
                        f"{src.use.value} {self.type(src.element)}")
            else:
                a, b, c = (self.value(v, pad) for v in (src.start, src.stop, src.step))
                text = f"count {a} .. {b} step {c}"
            return self.body(f"{n}foreach {s.local.name} {text}", s.body, pad, braces, True)
        return [pad + self.simple(s, pad)]

    def simple(self, s: Stmt, pad: str) -> str:
        self.write_one()
        n = _number(s)
        if isinstance(s, Store):
            return f"{n}{self.place(s.place, pad)} = {self.value(s.value, pad)}"
        if isinstance(s, Clear):
            return f"{n}clear {s.local.name}"
        if isinstance(s, ExprStmt):
            return f"{n}expr {self.value(s.value, pad)}"
        if isinstance(s, (Break, Continue)):
            return n + ("break" if isinstance(s, Break) else "continue")
        if isinstance(s, Return):
            return n + "return" + (f" {self.value(s.value, pad)}" if s.value is not None else "")
        raise TypeError(f"no statement: {s!r}")

    # ------------------------------------------------------------- places

    def place(self, p: Place, pad: str = "") -> str:
        self.write_one()
        if isinstance(p, Local):
            return p.name
        if isinstance(p, Global):
            return f"@{self.names.glob(p)}"
        if isinstance(p, Pointee):
            v = p.value
            if isinstance(v, Read) and not (
                    isinstance(v.place, (Local, Field))
                    and _root_name(v.place) in VALUE_WORDS):
                return f"*{_number(v)}{self.place(v.place, pad)}"
            return f"*{self.value(v, pad)}"
        if isinstance(p, Field):
            of = self.place(p.place, pad)
            if isinstance(p.place, (Pointee, Global)):
                of = f"({of})"
            return f"{of}.{p.name}"
        raise TypeError(f"no place: {p!r}")

    # ------------------------------------------------------------- values

    def values(self, vs: Iterable[Value], pad: str) -> str:
        return ", ".join(self.value(v, pad) for v in vs)

    def value(self, v: Value, pad: str = "") -> str:
        self.write_one()
        return _number(v) + self.unnumbered(v, pad)

    def unnumbered(self, v: Value, pad: str) -> str:
        if isinstance(v, Literal):
            return f"{self.constant(v.value)}:{self.type(v.type)}"
        if isinstance(v, Read):
            return f"read {self.place(v.place, pad)}"
        if isinstance(v, Move):
            return f"move {self.place(v.place, pad)}"
        if isinstance(v, Borrow):
            return f"borrow {self.place(v.place, pad)}"
        if isinstance(v, Copy):
            return f"copy {self.value(v.value, pad)}"
        if isinstance(v, Op):
            checks = bracket(sorted(c.value for c in v.checks))
            return (f"{v.op.value}{checks}({self.values(v.args, pad)})"
                    f":{self.type(v.type)}")
        if isinstance(v, Convert):
            return (f"convert {'checked ' if v.checked else ''}{self.type(v.type)}"
                    f"({self.value(v.value, pad)})")
        if isinstance(v, Logic):
            return f"{v.op.value}({self.values((v.a, v.b), pad)})"
        if isinstance(v, Call):
            usual = self.scope.typing.declared(v) == v.type
            order = f" order {list(v.order)}" if v.order is not None else ""
            return (f"call {self.target(v.target)}"
                    f"{self.type_args(v.target.func, v.type_args)}"
                    f"({self.args(v, pad)}){order}{'' if usual else ':' + self.type(v.type)}")
        if isinstance(v, Construct):
            return f"construct {self.type(v.type)}({self.values(v.args, pad)})"
        if isinstance(v, Choose):
            return f"choose({self.values((v.cond, v.a, v.b), pad)})"
        if isinstance(v, Block):
            return self.block(v, pad)
        raise TypeError(f"no value: {v!r}")

    def constant(self, c: object) -> str:
        if isinstance(c, str):
            return quote(c)
        if isinstance(c, float):
            return float_text(c)
        return int_text(c) if isinstance(c, int) else ascii(c)

    def target(self, t: Fixed) -> str:
        new = "new " if t.new else ""
        name = self.names.func(t.func)
        # The only constructor of a class goes by the name of the class.
        cls = name.removesuffix(".__init__")
        return new + (cls if t.new and cls not in self.names.func.possible else name)

    def args(self, v: Call, pad: str) -> str:
        said = dict(v.elements)
        if len(said) != len(v.elements) or not said.keys() <= set(range(len(v.args))):
            raise ValueError(f"{v.elements!r} is not about the {len(v.args)} arguments of a call")
        return ", ".join((f"elements {said[k].value} " if k in said else "") + self.value(a, pad)
                         for k, a in enumerate(v.args))

    def type_args(self, func: FuncId, args: tuple[Type | int, ...]) -> str:
        texts = [self.type(a) for a in args]
        fn = self.index.functions.get(func)
        if len(texts) > 1 and fn is not None and len(fn.type_params) == len(texts):
            texts = [f"{p.name}={t}" for p, t in zip(fn.type_params, texts)]
        return bracket(texts)

    def block(self, v: Block, pad: str) -> str:
        simple = not any(isinstance(s, COMPOUND) for s in v.body)
        line = self.one_line(pad, lambda: self.block_line(v, pad)) if simple else None
        if line is not None:
            return line
        if self.room is not None:
            raise _TooLong
        inner = pad + "  "
        lines = [x for s in v.body for x in self.stmt(s, inner, True)]
        return "\n".join(["block {", *lines, f"{inner}=> {self.value(v.value, inner)}", pad + "}"])

    def block_line(self, v: Block, pad: str) -> str:
        parts = [*(self.simple(s, pad) for s in v.body), f"=> {self.value(v.value, pad)}"]
        return f"block {{ {'; '.join(parts)} }}"


def _number(x: Value | Stmt) -> str:
    return f"#{x.number} " if x.number is not None else ""


def _root_name(p: Place) -> str:
    while isinstance(p, Field):
        p = p.place
    return p.name if isinstance(p, Local) else ""


def _ranges(lines: Mapping[int, int]) -> list[str]:
    """`0-4: 8`: the nodes 0 to 4 are on line 8."""
    out: list[list[int]] = []
    for n in sorted(lines):
        if out and out[-1][1] == n - 1 and out[-1][2] == lines[n]:
            out[-1][1] = n
        else:
            out.append([n, n, lines[n]])
    return [f"{a}-{b}: {line}" if a != b else f"{a}: {line}" for a, b, line in out]


Item = Program | FunctionDecl | LocalDecl | Node | Type | Path | AnyPath | FuncId | ClassId


def to_text(item: Item, program: Program | None = None,
            function: FunctionDecl | None = None) -> str:
    """The text of `item`. A part of a program is written with the names of the
    `program` and of the `function` it stands in."""
    if isinstance(item, Program):
        return _Writer(item, None).write_program()
    w = _Writer(program, function)
    if isinstance(item, FunctionDecl):
        return "\n".join(w.function(item)) + "\n"
    if isinstance(item, Stmt):
        return "\n".join(w.stmt(item, "", False))
    if isinstance(item, Value):
        return w.value(item)
    if isinstance(item, Place):
        return w.place(item)
    if isinstance(item, Type):
        return w.type(item)
    if isinstance(item, LocalDecl):
        return w.local(item)
    if isinstance(item, (Path, AnyPath)):
        return w.path(item)
    if isinstance(item, FuncId):
        return w.names.func(item)
    if isinstance(item, ClassId):
        return w.names.cls(item)
    raise TypeError(f"no text for {item!r}")
