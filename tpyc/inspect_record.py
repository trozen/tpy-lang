"""The recording of one compile: `inspect/program.json` in its build directory."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeAlias

from tpyc import get_lib_dir
from tpyc.backend import Description, SourceFunction
from tpyc.compiler import CompiledModule, Compiler
from tpyc.identity_map import IdentityMap
from tpyc.parse.nodes import TpyFunction, is_module_declaration
from tpyc.parse.parser import split_source_lines
from tpyc.toolchain import replace_text
from tpyc.typesys import MethodSignature

SCHEMA = 2
UNUSED = "not used by this program"
REFUSED = "the program was refused"
INIT = "(init)"

# The first and the last line of a piece of the source.
Range: TypeAlias = list[int]
_Def: TypeAlias = ast.FunctionDef | ast.AsyncFunctionDef


def recording(compiler: Compiler, modules: Sequence[CompiledModule],
              found: Description) -> dict[str, object]:
    """What the page shows of a program, as JSON takes it."""
    # A program that has THIR has that of its entry module's code.
    why = UNUSED if any(f.thir is not None for f in found.functions) else REFUSED
    return {
        "schema": SCHEMA,
        "entry": next(m.name for m in modules if m.is_entry_point),
        # In the order they are searched; a directory can be given twice.
        "libraries": list(dict.fromkeys(map(_library, compiler.resolver.extra_dirs)))
                     if compiler.resolver else [],
        "modules": [_module(compiler, m, found, why) for m in modules],
        "errors": [{"module": e.module, "line": e.loc.line if e.loc is not None else None,
                    "message": e.message} for e in found.errors],
    }


def write(root: Path, recorded: dict[str, object]) -> Path:
    """Puts a recording into the build directory `root`, in place of the last one."""
    path = root / "inspect" / "program.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_text(path, json.dumps(recorded))
    return path


@dataclass
class _Row:
    """A function as the page lists it. `at`: the line it is sorted by. `made`: which of
    the module's functions with THIR were made of it."""
    label: str
    at: float
    ranges: list[Range]
    made: list[int] = field(default_factory=list)
    init: bool = False

    def shown(self, own: Sequence[SourceFunction], why: str) -> dict[str, object]:
        text = "\n".join(own[k].thir or "" for k in self.made) or None
        return {"label": self.label, "init": self.init, "ranges": self.ranges,
                "thir": text, "trees": self.made, "why": None if text else why}


def _module(compiler: Compiler, m: CompiledModule, found: Description,
            why: str) -> dict[str, object]:
    python = not compiler.is_plugin_module(m)
    source = m.ast.source_lines
    if not python and not source:
        source = split_source_lines(m.path.read_text(errors="replace"))
    own = [f for f in found.functions if f.module == m.name and f.thir is not None]
    numbers = IdentityMap((f.definition, k) for k, f in enumerate(own) if f.definition is not None)
    rows = _defined(m, _Source(m) if python else None, numbers)
    rows += [_Row(f.label, float("inf"), [], [k]) for k, f in enumerate(own)
             if f.definition is None and not f.module_code]
    code = _module_code(m, source, python)
    if code:
        rows.insert(0, _Row(INIT, 0, code, [k for k, f in enumerate(own) if f.module_code], init=True))
    return {"name": m.name, "path": str(m.path),
            # None: the program's own.
            "library": _library_of(compiler, m),
            "source": source,
            # In program order, which a cycle of imports makes another than the list's.
            "thir": "\n".join(f.thir or "" for f in own) or None,
            "trees": [f.tree for f in own],
            "functions": [r.shown(own, why) for r in rows]}


def _library_of(compiler: Compiler, m: CompiledModule) -> str | None:
    if m.is_entry_point or compiler.resolver is None:
        return None
    own = compiler.resolver.base_dir
    searched = [own, *compiler.resolver.extra_dirs]
    # The directory that its name starts from: a library can be inside another
    # one, or inside the program's directory.
    depth = m.name.count(".") + (m.path.stem == "__init__")
    root = m.path.parents[depth] if depth < len(m.path.parents) else None
    if root not in searched or compiler.is_plugin_module(m):
        # A frontend plugin can name a module as it likes.
        root = max((d for d in searched if m.path.is_relative_to(d)),
                   key=lambda d: len(d.parts), default=own)
    return None if root == own else _library(root)


def _library(directory: Path) -> str:
    """What the page calls a library: its directory, as short as it can be written."""
    if directory == get_lib_dir() / "tpy":
        return "standard library"
    return str(directory.relative_to(Path.cwd()) if directory.is_relative_to(Path.cwd())
               else directory)


def _defined(m: CompiledModule, source: _Source | None,
             numbers: IdentityMap[TpyFunction, int]) -> list[_Row]:
    """The functions and methods of a module in source order. A method that a
    macro adds comes after the others of its class. `source`: None if the module
    is not Python."""
    rows: list[_Row] = []
    # The two that `@auto_readonly` makes of one function are one row.
    written: dict[int, _Row] = {}
    added: IdentityMap[object, _Row] = IdentityMap()

    def add(f: TpyFunction | MethodSignature, owner: str, last: float) -> None:
        made = isinstance(f, TpyFunction) and f.is_macro_generated
        d = source.definition(f) if source is not None and not made else None
        one = (f.clone_of or f) if isinstance(f, TpyFunction) else f
        row = written.get(d.lineno) if d is not None else added.get(one)
        if row is None:
            ranges = []
            if source is None and not made and f.loc is not None:
                ranges = [[f.loc.line, f.loc.end_line or f.loc.line]]
            elif d is not None:
                ranges = source.ranges(d)
            row = _Row(f"{owner}{f.name}", ranges[0][0] if ranges else last, ranges)
            rows.append(row)
            if d is not None:
                written[d.lineno] = row
            else:
                added[one] = row
        k = numbers.get(f) if isinstance(f, TpyFunction) else None
        if k is not None:
            row.made.append(k)

    for f in m.ast.functions:
        if not f.is_genexpr:
            add(f, "", float("inf"))
    for c in m.ast.all_records():
        end = (c.loc.end_line or c.loc.line) if c.loc is not None else float("inf")
        for f in c.methods:
            add(f, f"{c.display_name}.", end)
    for p in m.ast.protocols:
        for s in p.methods:
            add(s, f"{p.name}.", float("inf"))
    return sorted(rows, key=lambda r: r.at)


class _Source:
    """Where the functions of a Python module stand. The compiler's nodes start at
    `def`, and know neither the decorators nor the implementation of an overload."""

    def __init__(self, m: CompiledModule) -> None:
        self.lines = m.ast.source_lines
        # By the line of its `def`: a function, and the statements it stands among.
        self.defs: dict[int, tuple[_Def, list[ast.stmt]]] = {}
        self.stubs = {f.overload_stub.loc.line
                      for f in (*m.ast.functions, *(f for c in m.ast.all_records()
                                                    for f in c.methods))
                      if f.overload_stub is not None and f.overload_stub.loc is not None}
        for node in ast.walk(ast.parse("\n".join(self.lines))):
            for _, body in ast.iter_fields(node):
                for d in body if isinstance(body, list) else ():
                    if isinstance(d, _Def):
                        self.defs[d.lineno] = d, body

    def definition(self, f: TpyFunction | MethodSignature) -> _Def | None:
        """The `def` of a function; None: the user did not write it, and its
        place is what it was made for."""
        d, _ = self.defs.get(f.loc.line, (None, ())) if f.loc is not None else (None, ())
        return d if d is not None and f.name == d.name else None

    def ranges(self, d: _Def) -> list[Range]:
        out = [self._lines(d)]
        if d.lineno in self.stubs:
            _, body = self.defs[d.lineno]
            out += [self._lines(s) for s in body if isinstance(s, _Def) and s.name == d.name
                    and s.lineno > d.lineno and s.lineno not in self.stubs][:1]
        return out

    def _lines(self, d: _Def) -> Range:
        assert d.end_lineno is not None
        first = min([d.lineno, *(e.lineno for e in d.decorator_list)])
        if d.decorator_list:
            # The tree has the place of what is decorated with, not of its `@`.
            while first > 1 and not self.lines[first - 1].lstrip().startswith("@"):
                first -= 1
        return [first, d.end_lineno]


def _module_code(m: CompiledModule, lines: list[str], python: bool) -> list[Range]:
    """Where the statements stand that a module runs itself."""
    if python:
        pieces = [(s.loc.line, s.end.line) for s in m.ast.run_statements
                  if isinstance(s.node, list) and not all(map(is_module_declaration, s.node))]
    else:
        # Sorted: a plugin may give them in another order than the source's.
        pieces = sorted((s.loc.line, s.loc.end_line or s.loc.line) for s in m.ast.top_level_stmts
                        if s.loc is not None and not is_module_declaration(s))
    out: list[Range] = []
    for first, last in pieces:
        between = lines[out[-1][1]:first - 1] if out else []
        if out and all(not line.strip() or line.lstrip().startswith("#") for line in between):
            out[-1][1] = max(out[-1][1], last)
        else:
            out.append([first, last])
    return out
