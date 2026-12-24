"""The tables a type's C++ spelling reads belong to a module's render env:
nothing writes them in place."""

from __future__ import annotations

import ast
from pathlib import Path


_RENDER_TABLES = frozenset({"native_cpp_names", "union_alias_names",
                            "wrapper_cpp_by_key", "local_qualified_cpp_names",
                            "local_qualified", "recursive_alias_render_scope"})
_MUTATORS = frozenset({"update", "clear", "pop", "popitem", "setdefault",
                       "__setitem__", "__delitem__"})


def _table_of(node) -> 'str | None':
    name = getattr(node, "id", getattr(node, "attr", None))
    return name if name in _RENDER_TABLES else None


def _store_sites(tree, path: str):
    """(path, enclosing function, what) for every store into a render table
    -- an item assignment or a mutating call -- or into the active render
    env."""
    def visit(node, func: str):
        for child in ast.iter_child_nodes(node):
            name = (child.name if isinstance(child, (ast.FunctionDef,
                                                     ast.AsyncFunctionDef))
                    else func)
            if isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = (child.targets if isinstance(child, ast.Assign)
                           else [child.target])
                for t in targets:
                    if isinstance(t, ast.Attribute) and t.attr == "render_env":
                        yield path, func, "render_env"
                    if isinstance(t, ast.Subscript) and _table_of(t.value):
                        yield path, func, "table"
            if (isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr in _MUTATORS
                    and _table_of(child.func.value)):
                yield path, func, "table"
            yield from visit(child, name)

    yield from visit(tree, "<module>")


def test_render_tables_are_written_only_where_they_are_built() -> None:
    # A render env is installed only by `compilation_context.rendering`; the
    # compiler's own slot is reset with a fresh compilation.
    root = Path(__file__).parent
    allowed = {("compilation_context.py", "rendering", "render_env"),
               ("compiler.py", "_init_shared", "render_env"),
               ("compiler.py", "prepare", "render_env")}
    found = set()
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if path.name.startswith("test_") or "/test_" in rel:
            continue
        found |= set(_store_sites(ast.parse(path.read_text()), rel))
    assert found <= allowed, sorted(found - allowed)
