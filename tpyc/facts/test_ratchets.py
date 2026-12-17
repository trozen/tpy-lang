"""Structural ratchets over the fact model (docs/ARCHITECTURE.md "Fact model").

Each test compares what the code does today against a committed list in
`tpyc/facts/ratchet/`; the lists only shrink. A new entry fails with the
site; an entry that no longer occurs fails too, so the list stays exact.
`python -m tpyc.facts.test_ratchets` rewrites the lists (review the diff:
growing one is a decision, not a chore).
"""

from __future__ import annotations

import ast
import dataclasses
from collections import Counter
import importlib
import inspect
from pathlib import Path

from tpyc.facts import (PROVIDER_LAYERS, _calls_provides, compiler_facts, discover_providers,
                         facts_of)
from tpyc.facts.doc import render_facts_doc
from tpyc.layers import layer_of_module

TPYC = Path(__file__).resolve().parent.parent
REPO = TPYC.parent
RATCHET = Path(__file__).resolve().parent / "ratchet"

# The info classes whose fields carry the compiler's facts, and where each
# is defined.
INFO_CLASSES = {
    "RecordInfo": "typesys", "FunctionInfo": "typesys", "ModuleInfo": "typesys",
    "ProtocolInfo": "typesys", "FieldInfo": "typesys", "PropertyInfo": "typesys",
    "ParamInfo": "typesys", "TypeAliasInfo": "typesys", "ModuleVarInfo": "typesys",
    "MethodSignature": "typesys", "RecursiveUnionInfo": "typesys",
    "TypeRegistry": "typesys", "EnumInfo": "type_def_registry",
    "TypeDef": "type_def_registry", "ScanResult": "prescan",
}


def _read(name: str) -> set[str]:
    path = RATCHET / name
    return {line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")}


def _check(name: str, found: set[str], what: str) -> None:
    known = _read(name)
    new, gone = sorted(found - known), sorted(known - found)
    assert not new, f"{what} not in tpyc/facts/ratchet/{name}:\n  " + "\n  ".join(new)
    assert not gone, (f"tpyc/facts/ratchet/{name} lists entries that no longer "
                      f"occur; delete them:\n  " + "\n  ".join(gone))


def _class_fields(cls: type) -> set[str]:
    if dataclasses.is_dataclass(cls):
        return {f.name for f in dataclasses.fields(cls)}
    # A plain class: the attributes its __init__ assigns.
    tree = ast.parse(inspect.getsource(cls))
    init = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    return {t.attr for n in ast.walk(init)
            for t in (n.targets if isinstance(n, ast.Assign)
                      else [n.target] if isinstance(n, ast.AnnAssign) else [])
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
            and t.value.id == "self"}


def census() -> set[str]:
    """Every field of the info classes that is not a managed fact: the
    legacy fields, each still read and written as a plain attribute."""
    out: set[str] = set()
    for cls_name, module in INFO_CLASSES.items():
        cls = getattr(importlib.import_module(f"tpyc.{module}"), cls_name)
        out |= {f"{cls_name}.{f}" for f in _class_fields(cls) - set(facts_of(cls))}
    return out


def test_fact_census() -> None:
    """A field added to an info class is either a managed fact (declared
    with `@fact` on its class) or, visibly, a new legacy field."""
    _check("legacy_fields.txt", census(), "fields that are neither a managed fact nor listed legacy")


def _source_files(*dirs: str) -> list[Path]:
    out = []
    for d in dirs:
        base = TPYC / d if d else TPYC
        for p in sorted(base.rglob("*.py")):
            if p.name.startswith("test_") or "__pycache__" in p.parts:
                continue
            out.append(p)
    return out


def _enclosing(tree: ast.AST) -> dict[int, str]:
    """id(node) -> the qualified name of the def enclosing it
    (`Class.method`, `outer.inner`; `<module>` at module level), so a ratchet
    entry names its site, not just its file."""
    owner: dict[int, str] = {}

    def walk(node: ast.AST, name: str) -> None:
        for ch in ast.iter_child_nodes(node):
            n = name
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                n = ch.name if name == "<module>" else f"{name}.{ch.name}"
            owner[id(ch)] = n
            walk(ch, n)
    walk(tree, "<module>")
    return owner


def _store_targets(node: ast.AST) -> list[ast.AST]:
    """The expressions a statement stores into (or deletes), tuple and list
    targets flattened."""
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    elif isinstance(node, ast.Delete):
        targets = list(node.targets)
    elif isinstance(node, (ast.For, ast.AsyncFor)):
        targets = [node.target]
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        targets = [node.optional_vars]
    elif isinstance(node, ast.comprehension):
        targets = [node.target]
    else:
        return []
    out: list[ast.AST] = []
    while targets:
        t = targets.pop()
        if isinstance(t, (ast.Tuple, ast.List)):
            targets.extend(t.elts)
        elif isinstance(t, ast.Starred):
            targets.append(t.value)
        else:
            out.append(t)
    return out


def _setattr_name(node: ast.AST, func: str = "setattr") -> str | None:
    """The attribute name a `setattr(obj, "name", value)` (or `func` =
    "delattr") call names."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == func and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)):
        return node.args[1].value
    return None


def scan_fact_writers(tree: ast.AST, rel: str, attrs: set[str]) -> set[str]:
    """`fact_writers` over one module's tree."""
    owner = _enclosing(tree)
    out: set[str] = set()
    for node in ast.walk(tree):
        for t in _store_targets(node):
            if isinstance(t, ast.Attribute) and t.attr in attrs:
                out.add(f"{rel}:{owner.get(id(node), '?')}: {ast.unparse(t)}")
        for func in ("setattr", "delattr"):
            name = _setattr_name(node, func)
            if name is not None and name in attrs:
                out.add(f"{rel}:{owner.get(id(node), '?')}: {func} {name}")
    return out


def fact_writers() -> set[str]:
    """Stores to a managed fact's attribute name anywhere in tpyc: an
    assignment, augmented assignment, deletion, or `setattr` / `delattr`
    with the name. A store that skips the class's `__setattr__` is
    `dict_access_sites`'."""
    attrs = {f.attr for f in compiler_facts()}
    out: set[str] = set()
    for path in _source_files(""):
        out |= scan_fact_writers(ast.parse(path.read_text(), str(path)),
                                 str(path.relative_to(TPYC)), attrs)
    return out


def test_fact_writers() -> None:
    """A managed fact is written only through `Fact.publish` by its
    provider; a plain store or deletion of one of the attribute names is
    listed (and raises under TPY_FACT_CHECKS=1 if it reaches a managed
    object)."""
    _check("fact_writers.txt", fact_writers(), "stores to a managed fact's attribute")


def scan_dict_access(tree: ast.AST, rel: str) -> set[str]:
    """`dict_access_sites` over one module's tree."""
    owner = _enclosing(tree)
    counts: Counter[tuple[str, str]] = Counter()
    for node in ast.walk(tree):
        token = None
        if isinstance(node, ast.Attribute):
            if node.attr == "__dict__":
                token = ".__dict__"
            elif (node.attr in ("__setattr__", "__delattr__")
                  and isinstance(node.value, ast.Name) and node.value.id == "object"):
                token = f"object.{node.attr}"
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "getattr" and len(node.args) >= 2
              and isinstance(node.args[1], ast.Constant)
              and node.args[1].value == "__dict__"):
            token = ".__dict__"
        elif isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Name) and node.func.id == "vars")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "vars"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "builtins")):
            token = "vars("
        if token is not None:
            counts[(owner.get(id(node), "?"), token)] += 1
    return {f"{rel}:{site}: {token} x{n}" for (site, token), n in counts.items()}


def dict_access_sites() -> set[str]:
    """Every `.__dict__`, `vars(` and `object.__setattr__` / `__delattr__`
    outside tpyc/facts/, by site (`file:Qualified.def: token xN`). Each one
    can read or write an attribute past the class's `__setattr__` -- the
    runtime guard on managed facts cannot see such a write -- so each site is
    listed, and a new one is reviewed."""
    out: set[str] = set()
    for path in _source_files(""):
        rel = path.relative_to(TPYC)
        if rel.parts[0] == "facts":
            continue
        out |= scan_dict_access(ast.parse(path.read_text(), str(path)), str(rel))
    return out


def test_dict_access_sites() -> None:
    """A store through `__dict__`, `vars()` or `object.__setattr__` skips the
    managed-fact guard; outside tpyc/facts/ each such site is listed."""
    _check("dict_access.txt", dict_access_sites(), "__dict__ / vars() / object.__setattr__ sites")


# The families of name-keyed tables (and their accessors) that answer a
# name by its spelling, parallel to the binding the name has where it is
# read (the namespace chain, the module's attribute cells): a site of one is
# a short-name lookup, and each family only shrinks.
# - alias tables: an alias is read from its module's attribute cell;
SHORT_NAME_ALIAS_TABLES = {"imported_type_alias_info", "register_type_alias",
                           "get_type_alias", "get_type_alias_info", "alias_decls"}
# - the registry's short-name getters;
SHORT_NAME_REGISTRY_GETTERS = {"get_function", "get_record", "get_enum",
                               "is_known_type"}
# - the parser's module-level name tables;
SHORT_NAME_PARSER_TABLES = {"_module_class_names", "_local_defs",
                            "_module_type_alias_names", "_live_type_aliases"}
# - the factory and protocol scans by spelling, called or imported;
SHORT_NAME_FUNCTIONS = {"find_factory_by_simple_name", "find_factory_in_module",
                        "scan_by_short_name"}
SHORT_NAME_ATTRS = (SHORT_NAME_ALIAS_TABLES | SHORT_NAME_REGISTRY_GETTERS
                    | SHORT_NAME_PARSER_TABLES | SHORT_NAME_FUNCTIONS)
# - the registry's own tables keyed by short name, read by key.
SHORT_NAME_REGISTRY_TABLES = {"functions", "records"}


def _registry_table_key_read(node: ast.AST) -> str | None:
    """The registry table `node` reads one key of (`registry.records[n]`,
    `registry.functions.get(n)`), else None."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "get":
        node = node.func.value
    elif isinstance(node, ast.Subscript):
        node = node.value
    else:
        return None
    if not (isinstance(node, ast.Attribute)
            and node.attr in SHORT_NAME_REGISTRY_TABLES):
        return None
    holder = node.value
    spelled = (holder.attr if isinstance(holder, ast.Attribute)
               else holder.id if isinstance(holder, ast.Name) else None)
    return f"registry.{node.attr}" if spelled == "registry" else None


def scan_short_name_binders(tree: ast.AST, rel: str) -> set[str]:
    """`short_name_binder_sites` over one module's tree."""
    owner = _enclosing(tree)
    counts: Counter[tuple[str, str]] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in SHORT_NAME_ATTRS:
            counts[(owner.get(id(node), "?"), f".{node.attr}")] += 1
        elif isinstance(node, ast.Name) and node.id in SHORT_NAME_FUNCTIONS:
            counts[(owner.get(id(node), "?"), node.id)] += 1
        elif (table := _registry_table_key_read(node)) is not None:
            counts[(owner.get(id(node), "?"), table)] += 1
    return {f"{rel}:{site}: {attr} x{n}" for (site, attr), n in counts.items()}


def short_name_binder_sites() -> set[str]:
    """Every read or write of a short-name table in tpyc/, by site
    (`file:Qualified.def: .table xN`, `function xN` for a direct call)."""
    out: set[str] = set()
    for path in _source_files(""):
        rel = path.relative_to(TPYC)
        out |= scan_short_name_binders(ast.parse(path.read_text(), str(path)), str(rel))
    return out


def test_short_name_binder_sites() -> None:
    """No new site reads a name by its spelling: the listed ones are the
    remaining short-name reads, and the list only shrinks."""
    _check("short_name_binders.txt", short_name_binder_sites(),
           "short-name table sites")


def test_short_name_binder_families() -> None:
    """One site of each family is a listed site."""
    tree = ast.parse(
        "def f(ctx, parser, name):\n"
        "    ctx.module_attributes.alias_decls.get(name)\n"
        "    ctx.registry.get_function(name)\n"
        "    name in parser._local_defs\n"
        "    find_factory_by_simple_name(name)\n"
        "    m.find_factory_by_simple_name(name)\n"
        "    find_factory_in_module(name, 'tpy')\n"
        "    ctx.registry.scan_by_short_name(name)\n"
        "    ctx.registry.functions.get(name)\n"
        "    registry.records[name]\n"
        "    ctx.registry.records.values()\n")
    assert scan_short_name_binders(tree, "m.py") == {
        "m.py:f: .alias_decls x1", "m.py:f: .get_function x1",
        "m.py:f: ._local_defs x1", "m.py:f: find_factory_by_simple_name x1",
        "m.py:f: .find_factory_by_simple_name x1",
        "m.py:f: find_factory_in_module x1",
        "m.py:f: .scan_by_short_name x1", "m.py:f: registry.functions x1",
        "m.py:f: registry.records x1"}


_MUTATORS = {"append", "extend", "insert", "add", "update", "pop", "clear",
             "remove", "discard", "setdefault", "popitem", "sort", "reverse",
             "difference_update", "intersection_update",
             "symmetric_difference_update", "__setitem__", "__delitem__"}


def _parse_node_fields() -> set[str]:
    """Field names of the parse-node classes (`Tpy*` in parse/nodes.py). A
    store to `x.<field>` from a post-sema stage counts whatever `x` is: the
    receiver's type is not known here, and a same-named field of a THIR or
    codegen class is listed rather than assumed."""
    out: set[str] = set()
    for c in ast.walk(ast.parse((TPYC / "parse" / "nodes.py").read_text())):
        if isinstance(c, ast.ClassDef) and c.name.startswith("Tpy"):
            out |= {b.target.id for b in c.body
                    if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)}
    return out


def _store_op(node: ast.AST) -> str:
    if isinstance(node, ast.Delete):
        return "del"
    if isinstance(node, ast.AugAssign):
        return "aug"
    return "store"


def scan_post_sema_writes(tree: ast.AST, rel: str, fields: set[str]) -> set[str]:
    """`post_sema_ast_writes` over one module's tree."""
    owner = _enclosing(tree)
    counts: Counter[tuple[str, str, str]] = Counter()

    def note(node: ast.AST, op: str, target: ast.AST) -> None:
        if isinstance(target, ast.Attribute) and not (
                isinstance(target.value, ast.Name) and target.value.id == "self"):
            counts[(owner.get(id(node), "?"), op, ast.unparse(target))] += 1

    # A local bound to a parse-node field (`args = node.args`), whose
    # mutation (`args.clear()`) mutates the field.
    aliases: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        # A loop over a node's statement lists binds each list itself
        # (`for body in stmt.sub_bodies(): body.clear()`).
        if (isinstance(node, ast.For) and isinstance(node.target, ast.Name)
                and isinstance(node.iter, ast.Call)
                and isinstance(node.iter.func, ast.Attribute)
                and node.iter.func.attr == "sub_bodies"):
            aliases.setdefault(owner.get(id(node), "?"), set()).add(node.target.id)
        if (isinstance(node, (ast.Assign, ast.AnnAssign))
                and isinstance(node.value, ast.Attribute) and node.value.attr in fields):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    aliases.setdefault(owner.get(id(node), "?"), set()).add(t.id)
    for node in ast.walk(tree):
        local = aliases.get(owner.get(id(node), "?"), set())
        for target in _store_targets(node):
            t = target
            while isinstance(t, ast.Subscript):
                t = t.value
            if (isinstance(t, ast.Attribute) and t.attr in fields
                    and not (isinstance(t.value, ast.Name) and t.value.id == "self")):
                counts[(owner.get(id(node), "?"), _store_op(node),
                        ast.unparse(target))] += 1
            # Through an alias: `args[0] = x`, `args += [x]`, `del args[0]`
            # (rebinding the alias itself, `args = ...`, writes nothing).
            elif (isinstance(t, ast.Name) and t.id in local
                    and (t is not target or isinstance(node, ast.AugAssign))):
                counts[(owner.get(id(node), "?"), _store_op(node),
                        ast.unparse(target))] += 1
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("setattr", "delattr") and len(node.args) >= 2):
            name = _setattr_name(node, node.func.id)
            if name is None or name in fields:
                counts[(owner.get(id(node), "?"), node.func.id,
                        ast.unparse(node.args[0]) + "." + (name or "?"))] += 1
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in _MUTATORS
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr in fields):
            note(node, node.func.attr + "()", node.func.value)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in _MUTATORS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in aliases.get(owner.get(id(node), "?"), ())):
            counts[(owner.get(id(node), "?"), node.func.attr + "()",
                    node.func.value.id)] += 1
    return {f"{rel}:{site}: {op} {target} x{n}"
            for (site, op, target), n in counts.items()}


def post_sema_ast_writes() -> set[str]:
    """Stores from thir/, mir/, codegen_cpp/ to an attribute named like a
    parse-node field, by site: `file:Qualified.def: <op> <target> xN`, the
    operation a store / del / aug / setattr / delattr / mutator call and the
    target its source text, so one write cannot trade places with another in
    the same file. A `setattr` with a computed name counts as `obj.?`."""
    fields = _parse_node_fields()
    out: set[str] = set()
    for path in _source_files("thir", "mir", "codegen_cpp"):
        out |= scan_post_sema_writes(ast.parse(path.read_text(), str(path)),
                                     str(path.relative_to(TPYC)), fields)
    return out


def test_post_sema_ast_writes() -> None:
    """THIR lowering, MIR and codegen read the analyzed AST; they never
    store into it (a fact they need belongs on a THIR node)."""
    _check("post_sema_ast_writes.txt", post_sema_ast_writes(), "parse-node stores after sema")


def test_facts_doc() -> None:
    """docs/FACTS.md is generated from the fact registry."""
    doc = REPO / "docs" / "FACTS.md"
    assert doc.read_text() == render_facts_doc(), (
        "docs/FACTS.md is stale; run `uv run python -m tpyc.facts.doc`")


def test_one_provider_per_fact() -> None:
    """Every compiler fact has exactly one provider, and it lives in sema or
    the driver (a second one, or one elsewhere, is refused at its
    `@provides`)."""
    discover_providers()
    facts = compiler_facts()
    assert facts and all(f.provider is not None for f in facts), [
        f.name for f in facts if f.provider is None]
    assert all(layer_of_module(f.provider) in PROVIDER_LAYERS for f in facts), [
        (f.name, f.provider) for f in facts]


def test_provider_discovery_sees_every_spelling() -> None:
    """A provider is found whatever spelling registers it."""
    for src in ("@provides(F)\ndef f(): ...", "@facts.provides(F)\ndef f(): ...",
                "g = provides(F)(f)",
                "from tpyc.facts import provides as owns\n@owns(F)\ndef f(): ..."):
        assert _calls_provides(ast.parse(src)), src
    assert not _calls_provides(ast.parse("# provides(F)\nx = 'provides('"))


def test_layer_of_module_outside_tpyc() -> None:
    assert layer_of_module("tpyc.sema.record_traits") == "sema"
    assert layer_of_module("sema.foo") == "UNCLASSIFIED"
    assert layer_of_module("compiler") == "UNCLASSIFIED"


def test_dict_bypasses_are_sites() -> None:
    """Each spelling that writes past `__setattr__` is a listed site."""
    tree = ast.parse(
        "def f(rec):\n"
        "    vars(rec).update(is_send=True)\n"
        "    object.__setattr__(rec, 'is_send', True)\n"
        "    object.__delattr__(rec, 'is_send')\n"
        "    rec.__dict__.update(is_sync=True)\n"
        "    rec.__dict__['is_sync'] = True\n"
        "    builtins.vars(rec)['is_send'] = True\n")
    assert scan_dict_access(tree, "m.py") == {
        "m.py:f: vars( x2", "m.py:f: object.__setattr__ x1",
        "m.py:f: object.__delattr__ x1", "m.py:f: .__dict__ x2"}


def test_getattr_dict_is_a_site() -> None:
    tree = ast.parse("def f(rec):\n    getattr(rec, '__dict__')['is_send'] = False\n")
    assert scan_dict_access(tree, "m.py") == {"m.py:f: .__dict__ x1"}


def test_post_sema_mutation_through_a_local_alias() -> None:
    """A local bound to a parse-node field, plainly or annotated, mutated
    by a call, a subscript store, an augmented assignment or a `del`;
    rebinding the local writes nothing."""
    src = ("class L:\n    def f(self, node):\n        args = node.args\n"
           "        args.clear()\n        args[:] = []\n        args += [1]\n"
           "        del args[0]\n        args = []\n"
           "    def g(self, node):\n        kw: list = node.args\n"
           "        kw[0] = 1\n")
    assert scan_post_sema_writes(ast.parse(src), "m.py", {"args"}) == {
        "m.py:L.f: clear() args x1", "m.py:L.f: store args[:] x1",
        "m.py:L.f: aug args x1", "m.py:L.f: del args[0] x1",
        "m.py:L.g: store kw[0] x1"}


def test_post_sema_mutation_through_sub_bodies() -> None:
    """A loop over a node's statement lists binds each list: clearing it
    clears the node's own branch."""
    src = ("def f(stmt):\n    for body in stmt.sub_bodies():\n"
           "        body.clear()\n")
    assert scan_post_sema_writes(ast.parse(src), "m.py", set()) == {
        "m.py:f: clear() body x1"}


def test_deletion_is_a_fact_write() -> None:
    tree = ast.parse("class C:\n"
                     "    def f(self, rec):\n"
                     "        del rec.is_send\n"
                     "        delattr(rec, 'is_sync')\n")
    assert scan_fact_writers(tree, "m.py", {"is_send", "is_sync"}) == {
        "m.py:C.f: rec.is_send", "m.py:C.f: delattr is_sync"}


def test_post_sema_entry_keeps_its_site() -> None:
    """Retiring one write cannot pay for another of the same attribute in
    the same file: the entry names the def, the operation and the target."""
    def scan(body: str) -> set[str]:
        src = f"class L:\n    def f(self, frame, expr):\n        {body}\n"
        return scan_post_sema_writes(ast.parse(src), "m.py", {"value", "loc"})
    assert scan("frame.value = 1") == {"m.py:L.f: store frame.value x1"}
    assert scan("frame.loc[i] = 1") == {"m.py:L.f: store frame.loc[i] x1"}
    assert scan("frame.loc[j] = 1") == {"m.py:L.f: store frame.loc[j] x1"}
    assert scan("frame.loc.reverse()") == {"m.py:L.f: reverse() frame.loc x1"}
    assert scan("[0 for frame.value in xs]") == {"m.py:L.f: store frame.value x1"}
    assert scan("expr.value = 1") == {"m.py:L.f: store expr.value x1"}
    assert scan("del frame.value") == {"m.py:L.f: del frame.value x1"}
    assert scan("frame.loc.append(1)") == {"m.py:L.f: append() frame.loc x1"}
    assert scan("setattr(frame, name, 1)") == {"m.py:L.f: setattr frame.? x1"}


def write_ratchets() -> None:
    header = "# {} (tpyc/facts/test_ratchets.py); only shrinks.\n"
    for name, found, what in (
            ("legacy_fields.txt", census(), "Info-class fields that are not managed facts"),
            ("fact_writers.txt", fact_writers(),
             "Plain stores and deletions of a managed fact's attribute name"),
            ("dict_access.txt", dict_access_sites(),
             "__dict__ / vars() / object.__setattr__ sites outside tpyc/facts/, per (file, def, token)"),
            ("post_sema_ast_writes.txt", post_sema_ast_writes(),
             "Stores to a parse-node field name in thir/, mir/, codegen_cpp/, per (file, def, operation, target)"),
            ("short_name_binders.txt", short_name_binder_sites(),
             "Reads and writes of a short-name table in tpyc/, per (file, def, table)")):
        (RATCHET / name).write_text(header.format(what) + "".join(
            f"{line}\n" for line in sorted(found)))


if __name__ == "__main__":
    write_ratchets()
