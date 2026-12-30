"""
TurboPython import processing.

Constants and logic for handling import statements during parsing.
"""

from __future__ import annotations
import ast
from enum import Enum
from functools import cache

from .nodes import (
    AllUpdate,
    ParseError, SourceLocation, RelativeImportKey,
    TpyImport, ParseWarning, ImportRecord,
)
from ..outer_names import OuterNames, Target
from ..modules.resolver import ModuleResolver

# Implicit stdlib modules -- always compiled by the compiler, so imports from
# these modules don't need TpyImport nodes for __tpy_init() ordering.
_IMPLICIT_MODULES = frozenset({"typing", "tpy", "builtins"})

# Private stub module -> the public module it declares the names of, for the
# stubs whose names the parser compares with a public pair (`("tpy", "Ptr")`):
# it does so before the imported stub, whose `cpp_namespace` states the public
# module, is read (`public_module_name`).
_PRIVATE_MODULE_PUBLIC_NAMES: dict[str, str] = {
    "tpy._bootstrap._decorators": "tpy",
    "tpy._bootstrap._extern": "tpy.extern",
    "tpy._core": "tpy",
    "tpy._core._containers": "tpy",
    "tpy._core._types": "tpy",
    "tpy._typing": "typing",
}


def imported_module_name(module_name: str) -> str:
    """The module an import from `module_name` names in the parser's pairs."""
    return _PRIVATE_MODULE_PUBLIC_NAMES.get(module_name, module_name)


class EvalKind(Enum):
    """When CPython evaluates the expression a name is read in, while the
    module holding it is imported."""
    # A base, a default, a decorator: evaluated by every CPython.
    EAGER = "eager"
    # An annotation of a def, a class body or the module: evaluated by
    # CPython before 3.14, unless `from __future__ import annotations`.
    ANNOTATION = "annotation"
    # A function body, a quoted annotation, a `type` alias value, a type
    # parameter bound: not evaluated at import.
    LAZY = "lazy"


class NonLiteralAllError(Exception):
    """Raised when __all__ is defined but not evaluable at compile time.

    Carries the offending value's AST node so the caller can surface a
    line/column in the user-facing diagnostic.
    """
    def __init__(self, message: str, node: 'ast.AST | None' = None):
        super().__init__(message)
        self.node = node


def _all_update_kind(node: ast.AST) -> str | None:
    """How a top-level statement updates `__all__`: "assign" (`=`, or an
    annotated `=` with a value), "augment" (an augmented assignment),
    "method" (`__all__.method(...)`), or None."""
    if isinstance(node, ast.Assign):
        if any(isinstance(target, ast.Name) and target.id == "__all__"
               for target in node.targets):
            return "assign"
        return None
    if (isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__all__" and node.value):
        return "assign"
    if (isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__all__"):
        return "augment"
    if (isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == "__all__"):
        return "method"
    return None


def _literal_names(value: ast.expr) -> tuple | None:
    """The names a literal `__all__` value lists, in source order (a set
    literal has no order of its own); None when it is no literal
    iterable of hashable values."""
    try:
        names = ast.literal_eval(value)
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)) and all(
                isinstance(e, ast.Constant) for e in value.elts):
            return tuple(dict.fromkeys(e.value for e in value.elts))
        return tuple(dict.fromkeys(names))
    except (ValueError, TypeError):
        return None


def read_module_all(tree: ast.Module) -> 'tuple[frozenset[str], SourceLocation] | None':
    """Capture the module's own `__all__` from its top-level scope.

    Returns `(literal frozenset, loc)` when `__all__` is defined as a
    compile-time literal (list / tuple / set); `loc` points at the
    literal's RHS so callers can emit diagnostics that pin the
    `__all__` declaration. Returns `None` when `__all__` is not
    defined. Raises `NonLiteralAllError` when `__all__` is defined but
    is not a literal.

    Mirrors the `__all__` branch of `scan_star_exports`; lives next to
    it so the parser can capture this without re-walking the source.
    """
    return module_all_run(tree)[0]


def module_all_run(tree: ast.Module) -> 'tuple[tuple[frozenset[str], SourceLocation] | None, list[AllUpdate | None]]':
    """`read_module_all`'s result, and the `__all__` update each statement
    of `tree.body` makes as CPython runs it (None for a statement that
    makes none). Only the final `=` value has to be a literal: an update
    whose names are not a literal set of strings -- a value a later `=`
    replaces, or a `+=` onto one -- has `names` None."""
    all_value: ast.expr | None = None
    standing: tuple | None = None
    extra_names: set = set()
    updates: list[AllUpdate | None] = []
    for node in tree.body:
        kind = _all_update_kind(node)
        if kind == "assign":
            all_value = node.value
            standing = _literal_names(node.value)
            extra_names.clear()
            updates.append(AllUpdate(_string_names(standing), False))
        elif kind == "augment":
            # `__all__ += [...]` extends the export set; anything dynamic
            # must be loud (silently dropping it surfaced as a misleading
            # unknown-name error at the import site).
            if all_value is None:
                raise NonLiteralAllError(
                    "__all__ += without a prior __all__ assignment", node.value)
            if not isinstance(node.op, ast.Add):
                raise NonLiteralAllError(
                    "__all__ only supports '+=' augmented assignment", node.value)
            added = _literal_names(node.value)
            if added is None:
                raise NonLiteralAllError(
                    "__all__ += value is not a compile-time literal", node.value)
            extra_names.update(added)
            updates.append(AllUpdate(
                _string_names(added) if standing is not None else None, True))
        elif kind == "method":
            raise NonLiteralAllError(
                "__all__ method mutation is not supported; "
                "use '__all__ += [...]'", node.value)
        else:
            updates.append(None)
    if all_value is None:
        return None, updates
    if standing is None:
        raise NonLiteralAllError(
            "__all__ is not a compile-time literal (must be a "
            "list / tuple / set of string literals)", all_value)
    return ((frozenset(standing) | extra_names,
             SourceLocation(all_value.lineno, all_value.col_offset)),
            updates)


def _string_names(names: tuple | None) -> tuple[str, ...] | None:
    if names is None or not all(isinstance(n, str) for n in names):
        return None
    return names


def scan_star_exports(source: str) -> frozenset[str]:
    """Determine which names a module exports for 'from X import *'.

    If ``__all__`` is defined as a literal, returns exactly those names.
    If ``__all__`` is defined but not a compile-time literal, raises
    ``NonLiteralAllError``.
    Otherwise returns all public top-level names (functions, classes,
    assignments, annotated assignments, and imported names) whose name
    does not start with ``_`` -- matching CPython semantics.
    """
    tree = ast.parse(source)
    explicit_all = read_module_all(tree)
    if explicit_all is not None:
        return explicit_all[0]

    # No __all__ -- collect all public top-level names (matching CPython)
    names: set[str] = set()
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("_"):
                names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            if not node.name.startswith("_"):
                names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if not node.target.id.startswith("_"):
                names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom) and node.names:
            if node.names[0].name != "*":
                for alias in node.names:
                    local = alias.asname or alias.name
                    if not local.startswith("_"):
                        names.add(local)
    return frozenset(names)


def _read_module_all(module_path: str) -> frozenset[str]:
    """Read star exports from a stdlib .py module under lib/tpy/."""
    # Deferred: tpyc.__init__ imports tpyc.parse, so top-level would be circular.
    from tpyc import get_lib_dir
    path = get_lib_dir() / "tpy" / module_path
    if not path.exists():
        return frozenset()
    return scan_star_exports(path.read_text())


_module_all_cache: dict[str, frozenset[str]] = {}


def _get_module_all(module_path: str) -> frozenset[str]:
    """Get __all__ from a module file (cached)."""
    if module_path not in _module_all_cache:
        _module_all_cache[module_path] = _read_module_all(module_path)
    return _module_all_cache[module_path]


def get_tpy_exports() -> frozenset[str]:
    """Get the set of names exported by 'from tpy import *' (cached)."""
    return _get_module_all("tpy/__init__.py")


def get_builtins_exports() -> frozenset[str]:
    """Get the set of names exported by builtins (cached)."""
    return _get_module_all("builtins.py")


def get_typing_exports() -> frozenset[str]:
    """Get the set of names exported by typing (cached)."""
    return _get_module_all("typing.py")


def _exports_layer(module: str, names: frozenset[str]) -> dict[str, Target]:
    return {n: Target(module, n) for n in names}


@cache
def builtins_layer() -> dict[str, Target]:
    """The lowest layer of every module's chain: what `builtins` exports."""
    return _exports_layer("builtins", get_builtins_exports())


def fragment_layer() -> dict[str, Target]:
    """What a macro's source fragment names without an import."""
    return (_exports_layer("typing", get_typing_exports())
            | _exports_layer("tpy", get_tpy_exports()) | builtins_layer())


def outer_name_miss(name: str) -> str | None:
    """What to say of a name nothing binds that `typing` or `tpy` exports."""
    for module in ("typing", "tpy"):
        if name in get_implicit_module_exports(module):
            return f"'{name}' requires: from {module} import {name}"
    return None


def get_implicit_module_exports(module_name: str) -> frozenset[str]:
    """Names exported by an implicit stdlib module (`tpy` / `builtins` /
    `typing`); empty when the module's stub is missing."""
    if module_name == "tpy":
        return get_tpy_exports()
    if module_name == "builtins":
        return get_builtins_exports()
    if module_name == "typing":
        return get_typing_exports()
    raise AssertionError(f"not an implicit stdlib module: {module_name!r}")


def _is_stdlib_submodule(module_name: str, name: str) -> bool:
    # Deferred: tpyc.__init__ imports tpyc.parse, so top-level would be circular.
    from tpyc import get_lib_dir
    # The resolver's lookup, so a case-insensitive filesystem cannot
    # resolve `Atomic` to `atomic.py`.
    return ModuleResolver(get_lib_dir() / "tpy").resolve(
        f"{module_name}.{name}") is not None


def is_parser_keyword(module_name: str, name: str) -> bool:
    """Check if a specific name from a module is a parser keyword.

    Only one name remains hardcoded: tpy.extern.builtin_decorator, which
    must be recognized before any .py stubs can be compiled (bootstrap).
    """
    return (name == "builtin_decorator" and "._" in module_name
            and imported_module_name(module_name) == "tpy.extern")


class ImportProcessor:
    """Processes and tracks import statements during parsing.

    Separates import validation and tracking (semantic concerns)
    from pure syntax parsing.
    """

    def __init__(self, warn_fn, module_name: str | None = None,
                 is_package_init: bool = False):
        self._warn = warn_fn
        self._module_name = module_name
        self._is_package_init = is_package_init
        self.chain = OuterNames(builtins_layer)
        self.records: list[ImportRecord] = []
        self.future_annotations = False

    def _import_target(self, module_name: str, original: str) -> Target:
        """What `from module_name import original` binds. A relative import
        has no resolved module yet: it is computed from the module's own name
        (a package `__init__.py` names its package, so level 1 is that package
        itself), and a private stub of the compiler's own package goes by the
        public name it declares."""
        if not RelativeImportKey.is_placeholder(module_name) or not self._module_name:
            return Target(module_name, original)
        decoded = RelativeImportKey.decode(module_name)
        parts = self._module_name.split(".")
        package = parts if self._is_package_init else parts[:-1]
        up = decoded.level - 1
        if up > len(package):
            return Target(module_name, original)
        base = package[:len(package) - up]
        absolute = ".".join(base + [decoded.partial] if decoded.partial else base)
        return Target(imported_module_name(absolute), original, held_by=absolute)

    def add_record(self, record: ImportRecord) -> None:
        """Keep import statement `record` and add what it binds to the chain.
        Only an implicit module's star is filled here, as the parser reads
        those names (`@readonly`, `Protocol`); another's names are known when
        the import component completes (`Compiler._complete_chains`)."""
        self.records.append(record)
        if record.star:
            assert record.from_module is not None
            self.chain.stars.append(record)
            if record.from_module in _IMPLICIT_MODULES:
                record.star_names = _exports_layer(
                    record.from_module, get_implicit_module_exports(record.from_module))
        for original, local in record.names:
            assert record.from_module is not None
            self.chain.imports[local] = self._import_target(record.from_module, original)
        for module, alias in record.modules:
            local = alias or module.split(".", 1)[0]
            self.chain.imports[local] = Target(module if alias else local, None)

    def process_import(self, node: ast.Import, imports: dict, user_module_imports: dict,
                       top_level_stmts: list) -> None:
        """Process 'import X' or 'import X as Y' statement."""
        self.add_record(ImportRecord(
            loc=SourceLocation(node.lineno, node.col_offset),
            modules=tuple((a.name, a.asname) for a in node.names)))
        for alias in node.names:
            module_name = alias.name
            local_name = alias.asname or module_name
            user_module_imports[module_name] = node.lineno
            if module_name not in imports:
                imports[module_name] = set()
            if not any(isinstance(s, TpyImport) and s.module_name == module_name for s in top_level_stmts):
                import_alias = local_name if local_name != module_name else None
                top_level_stmts.append(TpyImport(module_name=module_name, alias=import_alias, loc=SourceLocation(node.lineno, node.col_offset)))

    def _check_implicit_module_names(self, module_name: str, node: ast.ImportFrom) -> None:
        """Reject a `from tpy|typing|builtins import X` naming no export.

        Checked here because sema binds these modules' names leniently."""
        exports = get_implicit_module_exports(module_name)
        if not exports:
            return
        for alias in node.names:
            name = alias.name
            if name == "*" or name in exports:
                continue
            if _is_stdlib_submodule(module_name, name):
                raise ParseError(
                    f"'from {module_name} import {name}' does not bind the "
                    f"submodule yet; use 'import {module_name}.{name}' or "
                    f"'from {module_name}.{name} import ...'", alias)
            raise ParseError(
                f"'{name}' not found in module '{module_name}'", alias)

    def process_import_from(self, node: ast.ImportFrom, imports: dict, user_module_imports: dict,
                            top_level_stmts: list) -> None:
        """Process 'from X import Y' statement."""
        module_name = node.module
        level = node.level
        record_loc = SourceLocation(node.lineno, node.col_offset)
        star = any(alias.name == "*" for alias in node.names)
        record_names = () if star else tuple(
            (alias.name, alias.asname or alias.name) for alias in node.names)

        # Handle relative imports (level > 0)
        if level > 0:
            key = RelativeImportKey(level=level, line=node.lineno, col=node.col_offset, partial=module_name or "")
            placeholder = key.encode()
            self.add_record(ImportRecord(
                loc=record_loc, from_module=placeholder,
                names=record_names, star=star))

            # Track as user module import
            user_module_imports[placeholder] = node.lineno

            imports[placeholder] = set()
            for alias in node.names:
                if alias.name == "*":
                    top_level_stmts.append(TpyImport(
                        module_name=placeholder, level=level,
                        relative_name=module_name,
                        loc=SourceLocation(node.lineno, node.col_offset)))
                    return
                local_name = alias.asname or alias.name
                imports[placeholder].add((alias.name, local_name))

            # Each relative import statement gets its own TpyImport
            top_level_stmts.append(TpyImport(
                module_name=placeholder,
                level=level,
                relative_name=module_name,
                loc=SourceLocation(node.lineno, node.col_offset)
            ))
            return

        if module_name is None:
            raise ParseError("Invalid import: no module name", node)

        # Skip __future__ imports -- CPython compatibility, no-op for
        # TurboPython, except that `annotations` stops CPython evaluating
        # annotations at import.
        if module_name == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                self.future_annotations = True
            return
        self.add_record(ImportRecord(
            loc=record_loc, from_module=module_name,
            names=record_names, star=star))

        if module_name in _IMPLICIT_MODULES:
            self._check_implicit_module_names(module_name, node)

        if module_name == "tpy" and not star:
            imports.setdefault("tpy", set()).update(
                (alias.name, alias.asname or alias.name) for alias in node.names)
            return

        if star:
            imports.setdefault(module_name, set())
            if module_name == "tpy":
                return
            user_module_imports[module_name] = node.lineno
            if not any(isinstance(s, TpyImport) and s.module_name == module_name for s in top_level_stmts):
                top_level_stmts.append(TpyImport(module_name=module_name, loc=SourceLocation(node.lineno, node.col_offset)))
            return

        # Track all imported names in the imports dict
        imports.setdefault(module_name, set()).update(
            (alias.name, alias.asname or alias.name) for alias in node.names)

        # Trigger file resolution for any module with non-keyword names.
        if not all(is_parser_keyword(module_name, a.name) for a in node.names):
            user_module_imports[module_name] = node.lineno
            if not any(isinstance(s, TpyImport) and s.module_name == module_name for s in top_level_stmts):
                top_level_stmts.append(TpyImport(module_name=module_name, loc=SourceLocation(node.lineno, node.col_offset)))
