"""The import-layer ratchet: no new import goes against the layer order.

Every `tpyc` module belongs to a layer (shared < ast < frontend < sema /
interop < interop emit < driver); an import may go to its own layer or a
lower one. Today's violations are listed in `tpyc/facts/ratchet/layering.txt`, one per
(importer, imported module, kind, names); the list only shrinks: a new
violation fails, and so does an entry that no longer occurs. Kinds: `top`
(module level), `func` (inside a def), `tc` (under `if TYPE_CHECKING:`),
`pkg` (the package `__init__` an import of a submodule also runs).
Crossings legal by rank that go from emitted C++ back to sema (`soft`) are
listed in the same file, and ratchet the same way.

The packages under `packages/` have no ratchet: each imports the packages
`layers.PACKAGES` allows it, by their public names, and nothing else outside
the standard library.
"""

from __future__ import annotations

import ast
import os
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

from .layers import COMPILER_READERS, FOLDERS, PACKAGE_USER, PACKAGES, RANK, SOFT, layer_of

ROOT = Path(__file__).resolve().parent
RATCHET = ROOT / "facts" / "ratchet" / "layering.txt"
PACKAGE_ROOT = ROOT.parent / "packages"


def _is_test(name: str) -> bool:
    return name.startswith("test_") or name in ("conftest.py", "testing.py")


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
    `from tpyc import SemanticAnalyzer` counts as an import of sema."""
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
    """`import tpyc` then `tpyc.SemanticAnalyzer`: the package's lazy re-export
    loads the defining module, as `from tpyc import SemanticAnalyzer` does.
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
        if RANK.get(ld, 99) > RANK.get(ls, 99):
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
    """`from tpyc import SemanticAnalyzer` loads sema through the
    package's lazy re-export: it counts as an import of sema."""
    mods = _modules()
    node = ast.parse("from tpyc import SemanticAnalyzer, get_lib_dir").body[0]
    assert _resolve("typesys", False, node, mods, _lazy_exports(mods)) == [
        ("sema", "SemanticAnalyzer"), ("__init__", "get_lib_dir")]


def test_qualified_lazy_reexport_counts() -> None:
    """`import tpyc` (or `import tpyc.typesys`, which binds `tpyc` too)
    then `tpyc.SemanticAnalyzer` loads sema too; `import tpyc.typesys
    as ts` binds no `tpyc`."""
    mods = _modules()
    lazy = _lazy_exports(mods)
    for imp in ("import tpyc", "import tpyc.typesys", "import tpyc as t2, os"):
        name = "t2" if " as t2" in imp else "tpyc"
        tree = ast.parse(f"{imp}\n\ndef f():\n    return {name}.SemanticAnalyzer\n")
        assert qualified_lazy_uses(tree, lazy) == [("sema", "SemanticAnalyzer")], imp
    tree = ast.parse("import tpyc.typesys as ts\n\ndef f():\n    return tpyc.SemanticAnalyzer\n")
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


def public_names(package: str) -> frozenset[str]:
    """What a package under `packages/` offers to others: its `__all__`."""
    path = PACKAGE_ROOT / package / package / "__init__.py"
    if not path.exists():
        return frozenset()
    return frozenset(name for node in ast.parse(path.read_text(), str(path)).body
                     if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "__all__"
                     for name in ast.literal_eval(node.value))


def outside_imports(tree: ast.AST, package: str) -> list[str]:
    """What a module of `package` imports from elsewhere, the standard library
    left out."""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            # `from p import x` reaches an inner module as `import p.x` does.
            public = public_names(node.module) if node.module in PACKAGES else None
            names += [f"{node.module}.{a.name}" if public is not None and a.name not in public
                      else node.module for a in node.names]
    return sorted({n for n in names
                   if n.split(".")[0] not in (*sys.stdlib_module_names, package)})


def may_import(package: str, rel: str, name: str) -> bool:
    """Whether module `rel` of `package` may import `name`. Of the compiler,
    which has no public names, its one reading folder may import every part."""
    if name.split(".")[0] == "tpyc":
        return "tpyc" in PACKAGES[package] and COMPILER_READERS.get(package) == rel.split("/")[0]
    return name in PACKAGES[package]


def test_packages_import_what_they_may() -> None:
    found = {p.parent.name for p in PACKAGE_ROOT.glob("*/pyproject.toml")}
    assert found == set(PACKAGES)
    assert set(COMPILER_READERS) == {p for p, allowed in PACKAGES.items() if "tpyc" in allowed}
    bad = [f"{path.relative_to(PACKAGE_ROOT)}: {name}"
           for package in PACKAGES
           for path in sorted((PACKAGE_ROOT / package / package).rglob("*.py"))
           for name in outside_imports(ast.parse(path.read_text(), str(path)), package)
           if not may_import(package, str(path.relative_to(PACKAGE_ROOT / package / package)),
                             name)]
    assert not bad, ("imports a package may not have (layers.PACKAGES; a public name is "
                     "imported from the package itself):\n  " + "\n  ".join(bad))


def test_one_folder_of_a_package_imports_the_compiler() -> None:
    assert may_import("tpy_lower", "sema/types.py", "tpyc.typesys")
    assert not may_import("tpy_lower", "declarations.py", "tpyc.typesys")
    assert not may_import("tpy_thir", "sema/types.py", "tpyc")
    assert may_import("tpy_lower", "declarations.py", "tpy_thir")
    assert not may_import("tpy_lower", "sema/types.py", "tpy_thir.model.nodes")


def folders_imported(tree: ast.AST, package: str, folder: str) -> set[str]:
    """The parts of `package` that a module in its folder `folder` imports; ""
    is the package itself."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {(a.name.split(".") + [""])[1] for a in node.names
                      if a.name.split(".")[0] == package}
        elif isinstance(node, ast.ImportFrom):
            inside = [package, folder][:3 - node.level] if node.level else []
            path = inside + (node.module.split(".") if node.module else [])
            if path[0] == package:
                found |= {path[1]} if len(path) > 1 else {a.name for a in node.names}
    return found


def test_folders_of_a_package_import_those_before_them() -> None:
    bad = []
    for package, order in FOLDERS.items():
        root = PACKAGE_ROOT / package / package
        assert {p.name for p in root.iterdir() if p.name != "__pycache__"} == {
            *order, "__init__.py"}
        for k, folder in enumerate(order):
            for path in sorted((root / folder).rglob("*.py")):
                found = folders_imported(ast.parse(path.read_text(), str(path)), package, folder)
                bad += [f"{path.relative_to(PACKAGE_ROOT)}: {name or package}"
                        for name in sorted(found - set(order[:k + 1]))]
    assert not bad, "imports against the order in layers.FOLDERS:\n  " + "\n  ".join(bad)


def test_folders_imported() -> None:
    tree = ast.parse("from .rules import a\nfrom ..model.types import b\nfrom .. import text\n"
                     "from tpy_thir import Read\nimport tpy_thir.queries.index, os\n"
                     "import tpy_thir\n")
    assert folders_imported(tree, "tpy_thir", "check") == {
        "check", "model", "text", "Read", "queries", ""}


def test_packages_declare_what_they_may_import() -> None:
    for package, allowed in PACKAGES.items():
        text = (PACKAGE_ROOT / package / "pyproject.toml").read_text()
        declared = tomllib.loads(text)["project"]["dependencies"]
        names = ["tpyc" if d == "tpy-lang" else d.replace("-", "_") for d in declared]
        assert sorted(names) == sorted(allowed), package


def refused_package_imports(rel: str, tree: ast.AST) -> list[str]:
    """The imports of the packages that module `rel` of `tpyc` may not have. By
    their directory (`packages.x`) they are found in a checkout only."""
    return [name for name in outside_imports(tree, "tpyc")
            if name.split(".")[0] in (*PACKAGES, PACKAGE_ROOT.name)
            and not (rel == PACKAGE_USER and name in PACKAGES)]


def test_one_module_of_the_compiler_uses_the_packages() -> None:
    bad = [f"{rel}: {name}" for rel, path in _modules().items()
           for name in refused_package_imports(rel, ast.parse(path.read_text(), str(path)))]
    assert not bad, (f"only {PACKAGE_USER}.py imports the packages, and only what is public:\n  "
                     + "\n  ".join(bad))


def test_refused_package_imports() -> None:
    tree = ast.parse("import os, tpy_thir\nfrom tpy_mir import MirResult\n"
                     "from tpy_thir.model.nodes import walk\n"
                     "from packages.tpy_thir.tpy_thir import Read\nfrom packages import tpy_mir\n")
    private = ["packages", "packages.tpy_thir.tpy_thir", "tpy_thir.model.nodes"]
    assert refused_package_imports(PACKAGE_USER, tree) == private
    assert refused_package_imports("compiler", tree) == sorted([*private, "tpy_mir", "tpy_thir"])


def test_outside_imports() -> None:
    tree = ast.parse("import os, tpyc.sema\nfrom . import x\n"
                     "from tpy_thir import Read, check, text\n"
                     "from tpy_thir.model.nodes import walk\nfrom tpy_mir.text import y\n"
                     "def f():\n    import tomli\n")
    assert outside_imports(tree, "tpy_mir") == [
        "tomli", "tpy_thir", "tpy_thir.model.nodes", "tpy_thir.text", "tpyc.sema"]


def write_ratchet() -> None:
    viol, soft, _ = crossings()
    lines = ["# Imports against the layer order (tpyc/test_layering.py); only shrinks.",
             *sorted(viol), "", "# soft", *sorted(soft), ""]
    RATCHET.write_text("\n".join(lines))


if __name__ == "__main__":
    write_ratchet()
