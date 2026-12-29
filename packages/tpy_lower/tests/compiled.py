"""Programs as the compiler decided them, for the tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tpyc import get_lib_dir
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import CompiledModule, Compiler
from tpyc.typesys import FunctionInfo

from tpy_lower import Declarations, declarations
from tpy_lower.declarations import func_ids
from tpy_thir import ClassId, FuncId, Module, Program

CASES = Path(__file__).resolve().parents[3] / "tests" / "cases"


@dataclass(frozen=True)
class Read:
    """`classes`: every class, protocol and enum registered. `uses`: what
    the user's module calls, without what sema makes up for one call (`print`,
    the constructor as a function)."""
    declarations: Declarations
    registered: int
    classes: frozenset[ClassId]
    uses: frozenset[FuncId]


@contextmanager
def compiled(path: Path) -> Iterator[list[CompiledModule]]:
    compiler = Compiler(path, default_int="int32", lib_dirs=[get_lib_dir() / "tpy"])
    modules = compiler.compile()
    with activate_compiler(compiler):
        yield modules


def read(path: Path) -> Read:
    with compiled(path) as modules:
        ids = {id(f.info): fid for f, fid in func_ids(modules)}
        [entry] = [m for m in modules if m.is_entry_point]
        return Read(declarations(modules), len(ids), _registered(modules),
                    frozenset(ids[i] for i in _called(entry.ast) if i in ids))


def _registered(modules: list[CompiledModule]) -> frozenset[ClassId]:
    names = {t.qualified_name() for m in modules for r in _registries(m)
             for kind in ("records", "protocols", "enums")
             for t in getattr(r, kind, {}).values()}
    return frozenset(ClassId(*n.rsplit(".", 1)) for n in names)


def _registries(m: CompiledModule) -> list[object]:
    assert m.analyzer is not None
    return [m.analyzer.ctx.registry, *m.analyzer.ctx.registry.modules.values()]


def _called(tree: object) -> set[int]:
    """The ids of the registered functions that anything in the tree names."""
    out: set[int] = set()
    seen: set[int] = set()
    todo = [tree]
    while todo:
        x = todo.pop()
        if isinstance(x, (list, tuple, set, frozenset)):
            todo.extend(x)
        elif isinstance(x, dict):
            todo.extend(x.values())
        elif isinstance(x, FunctionInfo):
            out.add(id(x.root))
        elif id(x) not in seen and _is_part(x):
            seen.add(id(x))
            todo.extend(v for k, v in vars(x).items() if k != "loc")
    return out


def _is_part(x: object) -> bool:
    return hasattr(x, "__dict__") and (
        type(x).__module__ == "tpyc.parse.nodes"
        or type(x).__name__ in ("ResolvedBinop", "ResolvedUnaryop", "SubscriptDunders"))


def program(d: Declarations) -> Program:
    """The declarations alone, as a program that runs nothing."""
    names = dict.fromkeys((*(f.id.module for f in d.functions), *(c.id.module for c in d.classes),
                           *(p.id.module for p in d.protocols), *(b.id.module for b in d.builtins)))
    return Program(tuple(map(Module, names)), d.functions, d.classes, d.protocols, (),
                   next(iter(names)), d.builtins)
