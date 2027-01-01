"""The one place where the front end hands its analyzed modules to a backend.

The driver (`Compiler.emit_program`: the CLI, the REPL and the build of a
CPython extension), the IR dumps and the recording for tpy-inspect
(`Compiler.describe_program`) come through here: lowering, the checker, the
analysis and the C++ printer, one after the other. What a program has that
one of them does not know yet stops it with `NotSupportedError`, ordinary
errors at source lines, before a file is written; `describe` returns the
errors beside what it could make of the program.
"""

from __future__ import annotations

import ast
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, Iterator, Mapping, Sequence, TypeAlias

from tpy_analyze import Analysis, analyze, summarize
from tpy_cpp import Home, Source, print_program
from tpy_lower import NotSupported, Refused, func_ids, lower, module_name, source_lines
from tpy_mir import Gap, Gaps
from tpy_mir import to_text as mir_text
from tpy_thir import (
    AnyPath, ClassId, Effects, Failure, FuncId, FunctionDecl, Literal, Path, Place, Program, Stmt, Type,
    Value, check, fail_text, index_of, walk,
)
from tpy_thir import to_text as thir_text

from .codegen_error import CodeGenError
from .compilation_context import require_current_compiler
from .cpp_names import escape_cpp_name, is_kept, module_to_cpp_namespace, module_to_include_path
from .identity_map import IdentityMap
from .inspect_tree import Tree, tree_of
from .parse.module_settings import find_settings_header
from .parse.nodes import SourceLocation
from .source_comments import SourceText
from .typesys import FunctionInfo

if TYPE_CHECKING:
    from .compiler import CompiledModule
    from .diagnostics import Diagnostic
    from .parse.nodes import TpyFunction

# The modules of a program by the name that functions know them by.
_Files: TypeAlias = "Mapping[str, CompiledModule]"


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


@dataclass(frozen=True)
class SourceFunction:
    """A function and its THIR.

      `module`: the `CompiledModule.name` of the file it stands in.
      `definition`: the front end's node; None: it has no source.
      `module_code`: whether it is what a module runs itself.
      `thir`: its THIR as text. None: the program does not reach it, or has no THIR.
      `tree`: the nodes of that.
    """
    module: str
    definition: 'TpyFunction | None'
    label: str
    module_code: bool
    thir: str | None
    tree: Tree = None


@dataclass(frozen=True)
class Description:
    """What the backend makes of a program, and every error that stops it."""
    functions: tuple[SourceFunction, ...]
    errors: tuple[CodeGenError, ...]


class Dump(Enum):
    """An IR the CLI can print."""
    THIR = "thir"
    MIR = "mir"


class NotSupportedError(CodeGenError):
    """The program is valid; the backend cannot compile it yet. Holds every
    such place, one error each."""

    def __init__(self, errors: 'Sequence[CodeGenError]') -> None:
        first = errors[0]
        super().__init__(first.message, first.loc, first.filename)
        self.errors = tuple(errors)

    def format(self, filename: str = "<unknown>") -> str:
        return "\n".join(e.format(filename) for e in self.errors)


@contextmanager
def _deep() -> Iterator[None]:
    """Whatever the front end can follow is compiled: it makes fewer calls for each level
    of an expression than the steps here, and none for a chained comparison. A program
    deeper than this, too, is a `RecursionError`: Python guards its own stack."""
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(100 * limit)
    try:
        yield
    finally:
        sys.setrecursionlimit(limit)


@_deep()
def emit(modules: 'Sequence[CompiledModule]', options: CodeGenOptions, *,
         glue: bool) -> ProgramEmission:
    """The C++ of the analyzed program `modules`, in dependency order: of the
    user's modules, and of those of a library that the program uses something
    of. `glue` asks for an extension module's CPython glue too."""
    files = _by_name(modules)
    return _emitted(files, _lowered(files), options)


def _emitted(files: _Files, program: Program, options: CodeGenOptions) -> ProgramEmission:
    analysis = _analyzed(files, program)
    homes = {name: Home(module_to_cpp_namespace(m.name), module_to_include_path(m.name),
                        bool(m.ast.directives.includes))
             for name, m in files.items()}
    sources = (_sources(files, program, options.comment_line_numbers)
               if options.emit_source_comments else None)
    with _gaps(files, program):
        printed = print_program(program, analysis.results, homes, escape_cpp_name, is_kept,
                                main=not options.no_main, sources=sources)
    _refuse_settings(files, [name for name, m in files.items()
                             if name in printed and m.ast.directives.includes],
                     "a C++ header to include")
    return ProgramEmission([
        EmittedModule(m, ModuleSources(printed[name].header, printed[name].code))
        for name, m in files.items() if name in printed])


def _sources(files: _Files, program: Program, numbers: bool) -> dict[str, Source]:
    """What of the source of each module stands above its C++."""
    texts = {name: SourceText(m.ast.source_lines, numbers) for name, m in files.items()}
    signatures: dict[str, dict[FuncId, list[str]]] = {name: {} for name in files}
    definitions: dict[str, dict[FuncId, list[str]]] = {name: {} for name in files}
    printed = {f.id for f in index_of(program).written}
    for f, id in func_ids(files.values()):
        if id in printed:
            loc = f.info.body.loc
            signatures[id.module][id] = texts[id.module].signature(loc)
            definitions[id.module][id] = texts[id.module].definition(loc)
    for m in program.modules:
        if m.code is not None:
            definitions[m.name][m.code] = texts[m.name].statements(
                s.loc for s in files[m.name].ast.top_level_stmts)
    return {name: Source(signatures[name], definitions[name]) for name in files}


@_deep()
def dump(modules: 'Sequence[CompiledModule]', ir: Dump) -> str:
    """The text of the program's `ir`."""
    files = _by_name(modules)
    program = _lowered(files)
    if ir is Dump.THIR:
        return thir_text(program)
    analysis = _analyzed(files, program)
    return "\n".join((mir_text(program, analysis.results, summarize(program)),
                      *(mir_text(program, body) for body in analysis.bodies)))


@_deep()
def describe(modules: 'Sequence[CompiledModule]') -> Description:
    """The functions of a program with their THIR. The errors are part of the
    answer, not raised."""
    files = _by_name(modules)
    program = None
    made: dict[FuncId, tuple[str, Tree]] = {}
    errors: tuple[CodeGenError, ...] = ()
    try:
        program = _lowered(files)
        made = {f.id: (thir_text(f, program), _thir_tree(f, program)) for f in program.functions}
        # What is refused after lowering: the THIR is there all the same.
        _emitted(files, program, CodeGenOptions())
    except NotSupportedError as e:
        errors = e.errors
    except CodeGenError as e:
        errors = (e,)
    return Description(tuple(_described(files, program, made)), errors)


def _described(files: _Files, program: Program | None,
               made: Mapping[FuncId, tuple[str, Tree]]) -> Iterator[SourceFunction]:
    # A function is known by the module that names it, which can be another
    # than the file it stands in.
    home: IdentityMap[TpyFunction, str] = IdentityMap(
        (d, m.name) for m in files.values()
        for d in (*m.ast.functions, *(d for c in m.ast.all_records() for d in c.methods)))
    for m in program.modules if program is not None else ():
        if m.code is not None:
            yield SourceFunction(files[m.name].name, None, m.code.name, True, *made[m.code])
    for f, fid in func_ids(files.values()):
        # What a protocol asks for has no body, nor has what the compiler does itself.
        # The helper of a macro whose call was dropped is in no tree.
        definition = f.info.body if isinstance(f.info, FunctionInfo) else None
        if definition is not None and definition not in home:
            definition = None
        if definition is None and fid not in made:
            # There is nothing to show of it, and its module may have no file.
            continue
        module = home[definition] if definition is not None else files[fid.module].name
        yield SourceFunction(module, definition,
                             ".".join(filter(None, (fid.owner, fid.name))), False, *made.get(fid, (None, None)))


def _thir_tree(f: FunctionDecl, program: Program) -> Tree:
    def leaf(owner: object, x: object) -> str | None:
        if isinstance(x, (Type, FuncId, ClassId, Path, AnyPath)):
            return thir_text(x, program, f)
        if isinstance(owner, Effects) and isinstance(x, (str, Failure)):
            # A message can read like a kind of failure.
            return fail_text(x)
        if isinstance(owner, Literal):
            # Written as the text form does it, which has the type after the constant.
            return thir_text(replace(owner, number=None), program, f).removesuffix(
                f":{thir_text(owner.type, program, f)}")
        return None

    def text(x: object) -> str | None:
        # One that something is worked out for is no name.
        named = isinstance(x, Place) and not any(isinstance(n, Value) for n in walk(x))
        return thir_text(x, program, f) if named else None

    return tree_of(f, (Value, Stmt), f.lines, leaf, text)


def is_users(m: 'CompiledModule') -> bool:
    """Whether a module is compiled whole: no library has it, or it is the program itself."""
    # Not `Compiler.is_user_module`: the folder of a program may hold the library, too.
    return m.is_entry_point or not require_current_compiler()._is_lib_module(m)


def _by_name(modules: 'Sequence[CompiledModule]') -> _Files:
    # The file of the entry module is the one every caller names.
    if not any(m.is_entry_point for m in modules):
        raise RuntimeError("the backend got a program without an entry module: "
                           + (", ".join(m.name for m in modules) or "no modules"))
    return {module_name(m): m for m in modules}


def _analyzed(files: _Files, program: Program) -> Analysis:
    with _gaps(files, program):
        return analyze(program)


def _lowered(files: _Files) -> Program:
    """The program as THIR, checked."""
    _refuse_settings(files, [name for name, m in files.items() if m.ast.directives.ext_module],
                     "an extension module")
    try:
        program = lower(files.values(), is_users)
    except Refused as e:
        for module, problem in e.problems:
            if not isinstance(problem, NotSupported):
                raise _error(files, module, problem.line, str(problem)) from e
        raise NotSupportedError([_error(files, module, problem.line, f"compiling {problem}")
                                 for module, problem in e.problems]) from e
    for wrong in check(program):
        module = wrong.function.module if wrong.function is not None else program.entry
        raise _error(files, module, wrong.line, f"internal: {wrong.text} ({wrong.rule})")
    return program


def _error(files: _Files, module: str, line: int | None, message: str) -> CodeGenError:
    m = files[module]
    message, loc = m.analyzer.name_allocator.shown(
        message, SourceLocation(line) if line is not None else None)
    return CodeGenError(message, loc,
                        None if m.is_entry_point else os.path.relpath(m.path), m.name)


def _refuse_settings(files: _Files, modules: Sequence[str], what: str) -> None:
    """Refuses what the settings of these modules ask for."""
    errors = []
    for name in modules:
        errors.append(_error(files, name, _settings_line(files[name]),
                             f"compiling {what} is not supported yet"))
    if errors:
        raise NotSupportedError(errors)


def _settings_line(m: 'CompiledModule') -> int | None:
    try:
        header = find_settings_header(ast.parse("\n".join(m.ast.source_lines)))
    except SyntaxError:
        # The language of a frontend plugin, which has its settings elsewhere.
        return None
    return header.lineno if header is not None else None


@contextmanager
def _gaps(files: _Files, program: Program) -> Iterator[None]:
    """What the analysis or the printer does not know is an error of the program."""
    try:
        yield
    except Gaps as e:
        lines = source_lines(files.values())
        errors = [(*_place(lines, program, gap), gap) for gap in e.found]
        errors.sort(key=lambda found: (found[0], found[1] or 0))
        raise NotSupportedError([_error(files, module, line, f"compiling {gap}")
                                 for module, line, gap in errors]) from e


def _place(lines: Mapping[tuple[FuncId | ClassId, str | None], int | None],
           program: Program, gap: Gap) -> tuple[str, int | None]:
    """The module that a gap is in, and its line there."""
    if gap.of is not None:
        return gap.of[0].module, lines.get(gap.of)
    if gap.function is None:
        return program.entry, None
    # The code of a module is no function of the source, and has no line.
    line = gap.line if gap.line is not None else lines.get((gap.function, None))
    return gap.function.module, line
