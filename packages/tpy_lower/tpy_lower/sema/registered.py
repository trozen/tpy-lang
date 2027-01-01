"""What the compiler has registered: every class and function, and what they are
called. A `Func` or a `Cls` is what the other modules ask about.

All come in source order: file by file as compiled, what a file imports first,
and by position inside a file. What sema has no position for comes last in its
file or class, in the order it was registered: what a macro adds, and a
declaration that only names something the compiler does itself."""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeAlias

from tpyc.compilation_context import require_current_compiler
from tpyc.parse.nodes import SourceLocation, TpyRecord
from tpyc.qnames import PTR
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.typesys import FunctionInfo, MethodSignature, NominalType, ProtocolInfo, RecordInfo

from tpy_thir import ClassId

from ..errors import MissingFact, NotSupported

if TYPE_CHECKING:
    # It imports the backend, which imports this package.
    from tpyc.compiler import CompiledModule

Modules: TypeAlias = "Iterable[CompiledModule]"
Position: TypeAlias = tuple[float, float, float]


@dataclass(frozen=True, eq=False)
class Cls:
    """A registered class or protocol, and the analyzer of a module that knows
    it, which is asked about it."""
    info: RecordInfo | ProtocolInfo
    at: SemanticAnalyzer


@dataclass(frozen=True)
class Func:
    """A registered function, or one a protocol asks for, with the class it
    stands in, and an analyzer that knows it."""
    info: FunctionInfo | MethodSignature
    owner: Cls | None
    at: SemanticAnalyzer


def all_classes(modules: Modules) -> list[Cls]:
    """Every class and protocol once."""
    modules = list(modules)
    # Without it the compiler answers questions about types of the program with
    # "no", in silence.
    require_current_compiler()
    found: dict[str, Cls] = {}
    for table, at in tables(modules, "records", "protocols"):
        for c in table.values():
            found.setdefault(c.qualified_name(), Cls(c, at))
    positions = _class_positions(modules)
    nowhere = _position(math.inf, None)
    return [found[n] for n in sorted(found, key=lambda n: positions.get(n, nowhere))]


def _class_positions(modules: Modules) -> dict[str, Position]:
    """By qualified name: what is registered does not say where it stands."""
    out: dict[str, Position] = {}
    for i, m in enumerate(modules):
        for d in (*_with_nested(m.ast.records), *m.ast.protocols):
            info = (m.exports.records if isinstance(d, TpyRecord) else m.exports.protocols
                    ).get(d.name)
            if info is not None:
                out[info.qualified_name()] = _position(i, d.loc)
    return out


def _with_nested(records: Iterable[TpyRecord]) -> Iterator[TpyRecord]:
    for r in records:
        yield r
        yield from _with_nested(r.nested_records)


def _position(file: float, loc: SourceLocation | None) -> Position:
    return (file, loc.line, loc.column) if loc is not None else (file, math.inf, math.inf)


def all_enums(modules: Modules) -> list[ClassId]:
    """Every enum once."""
    return list(dict.fromkeys(id_of(t) for table, _ in tables(modules, "enums")
                              for t in table.values()))


def tables(modules: Modules, *names: str
            ) -> Iterator[tuple[Mapping[str, Any], SemanticAnalyzer]]:
    """The tables of these names of every module, each once, with an analyzer
    that can answer about what is in it: the first that has it in a table of its
    own, as a module comes after what it imports."""
    analyzers = [m.analyzer for m in modules]
    holders: list[tuple[Any, SemanticAnalyzer]] = [
        (a.ctx.registry, a) for a in analyzers if a is not None]
    # Most analyzers share one list of all modules.
    shared = {id(r.modules): (r.modules, a) for r, a in reversed(holders)}
    seen: set[int] = set()
    for holder, at in (*holders, *((i, a) for ms, a in reversed(shared.values())
                                   for i in ms.values())):
        for table in (getattr(holder, n) for n in names if hasattr(holder, n)):
            if id(table) not in seen:
                seen.add(id(table))
                yield table, at


def all_functions(modules: Modules) -> list[Func]:
    """Every function outside a class once, a copy made for a call never."""
    modules = list(modules)
    file = {id(m.analyzer): i for i, m in enumerate(modules)}
    found: dict[int, Func] = {}
    for table, at in tables(modules, "functions"):
        for overloads in table.values():
            for f in overloads:
                found.setdefault(id(f.root), Func(f.root, None, at))
    return sorted(found.values(), key=lambda f: _position(file[id(f.at)], _loc(f)))


def methods(c: Cls) -> list[Func]:
    """The methods of a class, with those of its properties."""
    if isinstance(c.info, ProtocolInfo):
        # Registered in source order, without their positions.
        return [Func(m, c, c.at) for m in c.info.methods]
    found = [f for overloads in c.info.methods.values() for f in overloads]
    found += [f for p in c.info.properties.values() for f in p.accessors]
    return sorted((Func(f.root, c, c.at) for f in found), key=lambda f: _position(0, _loc(f)))


def name(f: Func) -> str:
    return f.info.name


def line(f: Func) -> int | None:
    loc = _loc(f)
    return loc.line if loc is not None else None


def _loc(f: Func) -> SourceLocation | None:
    if isinstance(f.info, MethodSignature):
        return f.info.loc
    return f.info.body.loc if f.info.body is not None else None


def class_id(c: Cls) -> ClassId:
    return id_of(c.info)


def id_of(t: RecordInfo | ProtocolInfo | NominalType) -> ClassId:
    return ClassId(t.qualified_name().removesuffix("." + t.name), t.name)


def declaring(c: Cls) -> SemanticAnalyzer:
    """The analyzer of the module that the class is written in, the only one that knows the
    expressions there."""
    assert isinstance(c.info, RecordInfo)
    module = c.info.defining_module or class_id(c).module
    found = require_current_compiler().compiled_module(module)
    if found is None or found.analyzer is None:
        raise MissingFact(None, f"analyzer of {module}", "the compiler")
    return found.analyzer


def is_protocol(c: Cls) -> bool:
    return isinstance(c.info, ProtocolInfo)


def refuse_kind(c: Cls) -> None:
    """A class that is no plain class."""
    if isinstance(c.info, ProtocolInfo):
        what = ("a protocol that is dispatched at run time" if c.info.is_dynamic else
                "a protocol with fields" if c.info.fields else None)
    else:
        # One with a C++ type is a type, also where nothing is declared of it but that.
        only_a_word = c.info.is_keyword_stub and c.info.native_name is None
        what = ("a name that only means something in an annotation" if only_a_word else
                "a Ptr" if c.info.qualified_name() == PTR else
                "the methods of an enum" if c.info.enum_companion_of is not None else
                "a class with a base class" if c.info.parents else
                "a TypedDict" if c.info.is_typed_dict else
                "a class with @native and fields" if c.info.is_native and c.info.fields else None)
    if what is not None:
        raise NotSupported(None, what)
