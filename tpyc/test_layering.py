"""The import-layer ratchet: no new import goes against the layer order.

Every `tpyc` module belongs to a layer (shared < ast < frontend < sema <
thir core < thir lowering < mir / thir emit < codegen < driver); an import
may go to its own layer or a lower one, and a few same-rank pairs are
forbidden (THIR consumers read THIR, never sema or the lowering). Today's
violations are listed in `tpyc/facts/ratchet/layering.txt`, one per
(importer, imported module, kind, names); the list only shrinks: a new
violation fails, and so does an entry that no longer occurs. Kinds: `top`
(module level), `func` (inside a def), `tc` (under `if TYPE_CHECKING:`),
`pkg` (the package `__init__` an import of a submodule also runs).
Crossings legal by rank but across the THIR boundary (`soft`) are listed
in the same file, and ratchet the same way.
"""

from __future__ import annotations

import ast
import os
from collections import defaultdict
from pathlib import Path

from .layers import FORBIDDEN, RANK, SOFT, layer_of

ROOT = Path(__file__).resolve().parent
RATCHET = ROOT / "facts" / "ratchet" / "layering.txt"


def _is_test(name: str) -> bool:
    return name.startswith("test_") or name in ("conftest.py", "testutil.py")


def _modules() -> dict[str, Path]:
    mods: dict[str, Path] = {}
    for dirpath, _dirs, files in os.walk(ROOT):
        if "__pycache__" in dirpath:
            continue
        for f in files:
            if f.endswith(".py") and not _is_test(f):
                p = Path(dirpath) / f
                rel = str(p.relative_to(ROOT))[:-3]
                if rel.endswith("/__init__"):
                    rel = rel[: -len("/__init__")]
                mods[rel] = p
    return mods


def _lazy_exports(mods: dict[str, Path]) -> dict[str, dict[str, str]]:
    """Each package's PEP 562 re-exports (`_LAZY_EXPORTS` in its
    `__init__`): package -> {name: the module that defines it}, so
    `from tpyc import CodeGenerator` counts as an import of codegen_cpp."""
    out: dict[str, dict[str, str]] = {}
    for rel, path in mods.items():
        if path.name != "__init__.py":
            continue
        for node in ast.parse(path.read_text(), str(path)).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "_LAZY_EXPORTS"
                    and isinstance(node.value, ast.Dict)):
                prefix = "" if rel == "__init__" else rel + "/"
                out[rel] = {k.value: prefix + v.value
                            for k, v in zip(node.value.keys, node.value.values)
                            if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)}
    return out


def _resolve(cur: str, is_pkg: bool, node: ast.AST,
             mods: dict[str, Path],
             lazy: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
    """(imported module, name) pairs inside tpyc for an import node; a
    package's lazy re-export resolves to the module defining the name."""
    def norm(dotted: str) -> str | None:
        r = dotted.replace(".", "/")
        while r and r not in mods:
            if "/" not in r:
                return None
            r = r.rsplit("/", 1)[0]
        return r or None
    out: list[tuple[str, str]] = []
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.name.startswith("tpyc."):
                t = norm(a.name[5:])
                if t:
                    out.append((t, "*"))
        return out
    assert isinstance(node, ast.ImportFrom)
    if node.level == 0:
        if not node.module or not (node.module == "tpyc"
                                   or node.module.startswith("tpyc.")):
            return out
        base = node.module[5:] if node.module != "tpyc" else ""
    else:
        pkg = cur.split("/") if is_pkg else cur.split("/")[:-1]
        if node.level > 1:
            pkg = pkg[: len(pkg) - (node.level - 1)]
        base = ".".join(pkg + ([node.module] if node.module else []))
    for a in node.names:
        cand = f"{base}.{a.name}" if base else a.name
        if cand.replace(".", "/") in mods:
            out.append((cand.replace(".", "/"), "*"))
            continue
        t = norm(base) if base else "__init__"
        if not t:
            continue
        target = lazy.get(t, {}).get(a.name)
        if target is not None and target in mods:
            out.append((target, a.name))
        else:
            out.append((t, a.name))
    return out


def _imports(tree: ast.AST):
    """Yield (import node, kind) with kind top / func / tc."""
    def visit(node: ast.AST, kind: str):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.If):
                t = ch.test
                if ((isinstance(t, ast.Name) and t.id == "TYPE_CHECKING")
                        or (isinstance(t, ast.Attribute) and t.attr == "TYPE_CHECKING")):
                    for b in ch.body:
                        yield from one(b, "tc")
                    for b in ch.orelse:
                        yield from one(b, kind)
                    continue
            yield from one(ch, kind)

    def one(node: ast.AST, kind: str):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node, kind
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and kind == "top":
            kind = "func"
        yield from visit(node, kind)

    yield from visit(tree, "top")


def qualified_lazy_uses(tree: ast.AST, lazy: dict[str, dict[str, str]]
                        ) -> list[tuple[str, str]]:
    """`import tpyc` then `tpyc.CodeGenerator`: the package's lazy re-export
    loads the defining module, as `from tpyc import CodeGenerator` does.
    (defining module, name) per such attribute read."""
    # `import tpyc.typesys` binds `tpyc` too; `import tpyc.typesys as ts`
    # binds only the submodule.
    names = {(a.asname or a.name) if a.name == "tpyc" else "tpyc"
             for node in ast.walk(tree) if isinstance(node, ast.Import)
             for a in node.names
             if a.name == "tpyc" or (a.name.startswith("tpyc.") and a.asname is None)}
    exports = lazy.get("__init__", {})
    return [(exports[node.attr], node.attr) for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id in names and node.attr in exports]


def crossings() -> tuple[set[str], set[str], set[str]]:
    """(violations, soft crossings, unclassified modules), each violation
    or crossing spelled `src -> dst [kind] names`."""
    mods = _modules()
    lazy = _lazy_exports(mods)
    found: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for rel, path in mods.items():
        tree = ast.parse(path.read_text(), str(path))
        is_pkg = path.name == "__init__.py"
        for target, name in qualified_lazy_uses(tree, lazy):
            if target in mods and target != rel:
                found[(rel, target, "func")].add(name)
        for node, kind in _imports(tree):
            for target, name in _resolve(rel, is_pkg, node, mods, lazy):
                if target != rel:
                    found[(rel, target, kind)].add(name)
                # An import of `a.b.c` also runs the packages `a` and `a.b`.
                parts = target.split("/")
                for i in range(1, len(parts)):
                    pkg = "/".join(parts[:i])
                    if (pkg in mods and mods[pkg].name == "__init__.py"
                            and pkg != rel and not rel.startswith(pkg + "/")):
                        found[(rel, pkg, "pkg")].add("<package>")
    viol: set[str] = set()
    soft: set[str] = set()
    unclassified = {m for m in mods if layer_of(m) == "UNCLASSIFIED"}
    for (src, dst, kind), names in found.items():
        ls, ld = layer_of(src), layer_of(dst)
        if ls == ld:
            continue
        line = f"{src} -> {dst} [{kind}] {','.join(sorted(names))}"
        if RANK.get(ld, 99) > RANK.get(ls, 99) or (ls, ld) in FORBIDDEN:
            viol.add(line)
        elif (ls, ld) in SOFT:
            soft.add(line)
    return viol, soft, unclassified


def _ratchet() -> tuple[set[str], set[str]]:
    viol: set[str] = set()
    soft: set[str] = set()
    section = viol
    for raw in RATCHET.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            if line == "# soft":
                section = soft
            continue
        section.add(line)
    return viol, soft


def test_layering_ratchet() -> None:
    viol, soft, unclassified = crossings()
    assert not unclassified, f"modules with no layer: {sorted(unclassified)}"
    known_viol, known_soft = _ratchet()
    new = sorted((viol - known_viol) | (soft - known_soft))
    gone = sorted((known_viol - viol) | (known_soft - soft))
    assert not new, ("imports against the layer order (see the module "
                     "docstring):\n  " + "\n  ".join(new))
    assert not gone, (f"{RATCHET.name} lists imports that no longer occur; "
                      "delete them:\n  " + "\n  ".join(gone))


def test_lazy_reexport_resolves_to_defining_module() -> None:
    """`from tpyc import CodeGenerator` loads the backend through the
    package's lazy re-export: it counts as an import of codegen_cpp."""
    mods = _modules()
    node = ast.parse("from tpyc import CodeGenerator, get_lib_dir").body[0]
    assert _resolve("typesys", False, node, mods, _lazy_exports(mods)) == [
        ("codegen_cpp", "CodeGenerator"), ("__init__", "get_lib_dir")]


def test_qualified_lazy_reexport_counts() -> None:
    """`import tpyc` (or `import tpyc.typesys`, which binds `tpyc` too)
    then `tpyc.CodeGenerator` loads the backend too; `import tpyc.typesys
    as ts` binds no `tpyc`."""
    mods = _modules()
    lazy = _lazy_exports(mods)
    for imp in ("import tpyc", "import tpyc.typesys", "import tpyc as t2, os"):
        name = "t2" if " as t2" in imp else "tpyc"
        tree = ast.parse(f"{imp}\n\ndef f():\n    return {name}.CodeGenerator\n")
        assert qualified_lazy_uses(tree, lazy) == [("codegen_cpp", "CodeGenerator")], imp
    tree = ast.parse("import tpyc.typesys as ts\n\ndef f():\n    return tpyc.CodeGenerator\n")
    assert qualified_lazy_uses(tree, lazy) == []


def star_imports_in(tree: ast.AST, rel: str) -> list[str]:
    """The `from <tpyc module> import *` statements of one module: a star
    import of a package with lazy re-exports (`__all__` naming them) loads
    whatever they name, so the layer check cannot know what it imports."""
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.ImportFrom)
                and any(a.name == "*" for a in node.names)
                and (node.level > 0 or node.module == "tpyc"
                     or (node.module or "").startswith("tpyc."))):
            out.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
    return out


def test_no_star_import_of_tpyc() -> None:
    """Every module, test modules and conftest files included."""
    paths = [p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts]
    paths.append(ROOT.parent / "conftest.py")
    assert any(p.name.startswith("test_") for p in paths)
    found = [line for path in paths
             for line in star_imports_in(ast.parse(path.read_text(), str(path)),
                                         str(path.relative_to(ROOT.parent)))]
    assert not found, ("star imports of a tpyc module (name what is imported):\n  "
                       + "\n  ".join(found))


def test_star_import_detected() -> None:
    tree = ast.parse("from tpyc import *\nfrom . import *\nfrom os import *\n"
                     "from tpyc.sema import analyzer\n")
    assert star_imports_in(tree, "typesys") == [
        "typesys:1: from tpyc import *", "typesys:2: from . import *"]


def write_ratchet() -> None:
    viol, soft, _ = crossings()
    lines = ["# Imports against the layer order (tpyc/test_layering.py); only shrinks.",
             *sorted(viol), "", "# soft", *sorted(soft), ""]
    RATCHET.write_text("\n".join(lines))


if __name__ == "__main__":
    write_ratchet()
