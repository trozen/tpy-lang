"""How the text form spells names and types."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Hashable, Iterable

from ..model.decls import (
    SELF, Failure, FunctionDecl, FunctionKind, LocalKind, ParamDecl, ParamKind, Program, TypeParam,
)
from ..model.nodes import FuncId, Global, Operation, float_bits
from ..model.types import (
    BigInt, Bool, Borrowed, Bytes, Char, ClassId, ClassType, FixedInt, Float, Ref, Str, Type,
    TypeVar, Unit,
)
from ..queries.index import Index
from ..queries.typing import Typing

PLAIN: dict[str, Type] = {
    "bool": Bool(), "char": Char(), "str": Str(), "bytes": Bytes(),
    "int": BigInt(), "unit": Unit(),
}
_PLAIN_NAME = {t: n for n, t in PLAIN.items()}
NUMBER_TYPE = re.compile(r"([iuf])([0-9]+)")

# Words a value starts with. After `*` a place may stand for reading it, so a
# local with one of these names is written there in full.
VALUE_WORDS = frozenset({
    "read", "move", "borrow", "copy", "and", "or", "call", "construct", "convert", "choose",
    "block", "True", "False", "None", "inf", "nan", *(o.value for o in Operation)})

NATIVE_FLAGS = ("carries_ref", "fixed_array")

# Written before a bound; `any` is left out.
KIND_WORDS = tuple(k.value for k in ParamKind if k is not ParamKind.ANY)



def quote(s: str) -> str:
    """As a Python literal: ASCII, on one line, in double quotes."""
    def one(c: str) -> str:
        n = ord(c)
        if c in '"\\':
            return "\\" + c
        if c == "\n":
            return "\\n"
        if 32 <= n < 127:
            return c
        return f"\\x{n:02x}" if n < 256 else f"\\u{n:04x}" if n < 0x10000 else f"\\U{n:08x}"
    return '"' + "".join(map(one, s)) + '"'


# What Python makes of `nan`.
_NAN_BITS = 0x7ff8 << 48


def float_text(v: float) -> str:
    """Tells apart what differs in its bits, which `repr` does not do for a nan."""
    bits = float_bits(v)
    return repr(v) if v == v or bits == _NAN_BITS else f"nan({bits:#x})"


def int_text(n: int) -> str:
    """Python refuses to write a very long number in decimal."""
    return hex(n) if n.bit_length() > 4096 else str(n)


def fail_text(f: str | Failure) -> str:
    return f.value if isinstance(f, Failure) else quote(f)


class Table[K: Hashable]:
    """For each thing the first of its spellings that no other thing has."""

    def __init__(self, things: Iterable[K], spellings: Callable[[K], list[str]],
                 taken: Callable[[str], bool] = lambda s: False) -> None:
        self.spellings = spellings
        every = {t: list(dict.fromkeys(spellings(t))) for t in dict.fromkeys(things)}
        count = Counter(s for ss in every.values() for s in ss)
        self.name: dict[K, str] = {}
        for t, ss in every.items():
            self.name[t] = next((s for s in ss if count[s] == 1 and not taken(s)), ss[-1])
        self.possible = set(count)

    def __call__(self, t: K) -> str:
        return self.name.get(t) or self.spellings(t)[-1]


def _in_module(module: str, names: list[str]) -> list[str]:
    # The colons keep `a.b` + `c` and `a` + `b.c` apart.
    return [*names, *(f"{module}.{n}" for n in names), f"{module}::{names[-1]}"]


def class_spellings(c: ClassId) -> list[str]:
    return _in_module(c.module, [c.name])


def owned(owner: str | None, name: str) -> str:
    return name if owner is None else f"{owner}.{name}"


def global_spellings(g: Global) -> list[str]:
    return _in_module(g.module, [owned(g.owner, g.name)])


def func_spellings(functions: Iterable[FunctionDecl],
                   names: Names) -> Callable[[FuncId], list[str]]:
    """A function goes by its name, or with as much of its declaration as tells
    it from the others: its parameters, its type parameters, its number."""
    decls = {f.id: f for f in functions}

    def spellings(id: FuncId) -> list[str]:
        path, f = owned(id.owner, id.name), decls.get(id)
        with_types = []
        if f is not None:
            params = [param_text(p, names) for p in f.params]
            has_self = f.kind is not FunctionKind.FUNCTION
            bounds = bracket(type_param_text(p, names) for p in f.type_params)
            with_types = [f"{path}({', '.join(params[has_self:])})",
                          f"{path}{bounds}({', '.join(params)})"]
        return _in_module(id.module, [path, *with_types, f"{path}#{id.overload}"])

    return spellings


def _is_type_word(s: str) -> bool:
    return s in PLAIN or s in ("readonly", "borrowed", *KIND_WORDS) \
        or NUMBER_TYPE.fullmatch(s) is not None


def class_table(classes: Iterable[ClassId], type_params: Iterable[str]) -> Table[ClassId]:
    params = {SELF.name, *type_params}
    return Table(classes, class_spellings, lambda s: s in params or _is_type_word(s))


def class_ids(p: Program) -> list[ClassId]:
    """Classes and protocols: a type names either."""
    return [*(c.id for c in p.classes), *(c.id for c in p.protocols)]


class Names:
    """How the text names the declarations of a program."""

    def __init__(self, p: Program) -> None:
        type_params = [q.name for ps in (*(c.type_params for c in p.classes),
                                         *(c.type_params for c in p.protocols),
                                         *(f.type_params for f in p.functions)) for q in ps]
        self.cls = class_table(class_ids(p), type_params)
        self.glob = Table((g.place for g in p.globals), global_spellings)
        self.func = Table((f.id for f in p.functions), func_spellings(p.functions, self))


class Scope:
    """What is known inside one function, or with None outside all of them."""

    def __init__(self, index: Index, fn: FunctionDecl | None) -> None:
        self.fn = fn
        self.typing = Typing(index, fn)
        names = [p.name for p in fn.params] if fn is not None else []
        count = Counter(names)
        # `result` is what the function returns.
        self.params = [n if count[n] == 1 and n != "result" else f"${k}"
                       for k, n in enumerate(names)]

    def param(self, number: int) -> str:
        return self.params[number] if 0 <= number < len(self.params) else f"${number}"


class Known:
    def __init__(self, program: Program) -> None:
        self.names = Names(program)
        self.index = Index(program)
        self._scope = Scope(self.index, None)

    def scope(self, fn: FunctionDecl | None) -> Scope:
        if self._scope.fn is not fn:
            self._scope = Scope(self.index, fn)
        return self._scope


NOTHING = Program((), (), (), (), (), "")


def known(program: Program) -> Known:
    """Kept on the program, which never changes, and with it the function asked
    about last: writing a program or a function part by part must not go over
    all its declarations each time."""
    kept = program.__dict__
    if "_known" not in kept:
        kept["_known"] = Known(program)
    found: Known = kept["_known"]
    return found


def index_of(program: Program) -> Index:
    """The declarations by their ids, made once for a program."""
    return known(program).index


def type_text(t: Type | int, names: Names) -> str:
    if isinstance(t, int):
        return int_text(t)
    if t in _PLAIN_NAME:
        return _PLAIN_NAME[t]
    if isinstance(t, FixedInt):
        return f"{'i' if t.signed else 'u'}{t.bits}"
    if isinstance(t, Float):
        return f"f{t.bits}"
    if isinstance(t, (Ref, Borrowed)):
        return (f"{'&' if isinstance(t, Ref) else 'borrowed '}{'readonly ' if t.readonly else ''}"
                f"{type_text(t.target, names)}")
    if isinstance(t, TypeVar):
        return f"${t.name}" if _is_type_word(t.name) else t.name
    if isinstance(t, ClassType):
        return names.cls(t.id) + bracket((type_text(a, names) for a in t.args), ",")
    raise TypeError(f"no type: {t!r}")


def type_param_text(p: TypeParam, names: Names) -> str:
    kind = [] if p.kind is ParamKind.ANY else [p.kind.value]
    bound = [type_text(p.bound, names)] if p.bound is not None else []
    return f"{p.name}: {' '.join([*kind, *bound])}" if kind or bound else p.name


def param_text(p: ParamDecl, names: Names) -> str:
    return f"{'owned ' if p.owned else ''}{type_text(p.type, names)}"


def overload_text(id: FuncId) -> str:
    """The first of its name goes without a number."""
    return f"{owned(id.owner, id.name)}{f'#{id.overload}' if id.overload else ''}"


def bracket(items: Iterable[str], comma: str = ", ") -> str:
    text = comma.join(items)
    return f"[{text}]" if text else ""


def usual_kind(id: FuncId) -> FunctionKind:
    return (FunctionKind.FUNCTION if id.owner is None else
            FunctionKind.INIT if id.name == "__init__" else FunctionKind.METHOD)


def usual_local_kind(name: str) -> LocalKind:
    return LocalKind.HIDDEN if name.startswith("_") else LocalKind.NAMED
