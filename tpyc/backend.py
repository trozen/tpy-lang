"""The one place where the front end hands its analyzed modules to a backend.

The driver (`Compiler.emit_program`: the CLI, the REPL and the build of a
CPython extension) and the IR dumps come through here. No backend is
connected: every program stops with `NotSupportedError`, an ordinary error
at a source line, before a file is written.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Iterable, Iterator, NoReturn, Sequence

from .codegen_error import CodeGenError
from .parse.nodes import (SourceLocation, TpyExprStmt, TpyImport, TpyIntLiteral, TpyModule,
                          TpyStmt, TpyStrLiteral)

if TYPE_CHECKING:
    from .compiler import CompiledModule
    from .diagnostics import Diagnostic


@dataclass(frozen=True)
class CodeGenOptions:
    """Options for C++ code generation."""
    emit_source_comments: bool = False  # Embed Python source as comments in generated C++
    comment_line_numbers: bool = True   # Include .py line numbers in source comments
    no_main: bool = False               # Skip main() generation, emit __tpy_main() only


@dataclass(frozen=True)
class ModuleSources:
    """One module's generated C++, before it is written to a `BuildLayout`.
    An empty `hpp` means the module emits no header (a native module), and
    an empty `cpp` beside it no files at all."""
    hpp: str
    cpp: str
    fwd: str | None = None
    inl: str | None = None
    ext_glue: str | None = None


@dataclass(frozen=True)
class EmittedModule:
    """One module of a program's emission and its files. `seconds` is the
    time the backend spent on it."""
    compiled: 'CompiledModule'
    sources: ModuleSources
    seconds: float = 0.0


@dataclass(frozen=True)
class ProgramEmission:
    """A program's C++: its modules in dependency order, and the warnings
    the backend found, each with its module."""
    modules: list[EmittedModule] = field(default_factory=list)
    warnings: 'list[tuple[CompiledModule, Diagnostic]]' = field(default_factory=list)


class Dump(Enum):
    """An IR the CLI can print."""
    THIR = "thir"
    MIR = "mir"


COMPILING_NOT_SUPPORTED = "compiling to C++ is not supported yet"


class NotSupportedError(CodeGenError):
    """The program is valid; the backend cannot compile it yet."""


def emit(modules: 'Sequence[CompiledModule]', options: CodeGenOptions, *,
         glue: bool) -> ProgramEmission:
    """The C++ of the analyzed program `modules`, in dependency order.
    `glue` asks for an extension module's CPython glue too."""
    _refuse(modules, COMPILING_NOT_SUPPORTED)


def dump(modules: 'Sequence[CompiledModule]', ir: Dump) -> str:
    """The text of the program's `ir`."""
    _refuse(modules, f"--dump-{ir.value} is not supported yet")


def _refuse(modules: 'Sequence[CompiledModule]', message: str) -> NoReturn:
    # The entry module: its file is the one every caller names.
    entry = next((m for m in modules if m.is_entry_point), None)
    if entry is None:
        raise RuntimeError("the backend got a program without an entry module: "
                           + (", ".join(m.name for m in modules) or "no modules"))
    raise NotSupportedError(message, _first_location(entry.ast))


def _first_location(module: TpyModule) -> SourceLocation | None:
    """Where the module's first definition or statement stands, or its first
    import when it has nothing else. None for an empty module and for one of
    bare constants, which do nothing: a docstring, or the line the REPL adds
    to its input."""
    def locations() -> Iterator[SourceLocation | None]:
        for definitions in (module.all_records(), module.functions,
                            module.protocols, module.enums):
            yield from (d.loc for d in definitions)
        yield from (s.loc for s in module.top_level_stmts
                    if not isinstance(s, TpyImport) and not _is_bare_constant(s))
        yield from (entry[1] for entry in module.type_aliases.values())

    def first(locs: Iterable[SourceLocation | None]) -> SourceLocation | None:
        return min((loc for loc in locs if loc is not None),
                   key=lambda loc: loc.line, default=None)
    return first(locations()) or first(
        s.loc for s in module.top_level_stmts if isinstance(s, TpyImport))


def _is_bare_constant(stmt: TpyStmt) -> bool:
    return isinstance(stmt, TpyExprStmt) and isinstance(
        stmt.expr, (TpyIntLiteral, TpyStrLiteral))
