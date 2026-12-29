"""Compute the set of external symbols a module's generated code references.

Per-module result keyed in `ModuleInfo.reached`. Used by codegen to drive
header inclusion via a transitive closure: when a consumer module reaches
module M, all M's reached external types must also be visible (so e.g.
native `__tpy__` "includes" propagate through field chains).

Walks all type-bearing positions in the module's resolved AST and extracts
cross-module `NominalType._module_qname` references. The walk is conservative
on the import-statement axis: a module's reach contains every symbol in
its `user_module_imports`, so this layer never strips imports the user
explicitly wrote. The new precision -- and the bug fix this lands -- is in
the transitive type-graph reach added on top.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..compilation_context import get_current_compiler
from ..identity_map import Shared
from ..module_names import module_from_qname
from ..parse.nodes import (
    TpyFunction,
    TpyModule,
    TpyProtocol,
    TpyRecord,
    TpyStmt,
    TpyVarDecl,
)
from ..typesys import (
    AliasRef,
    FunctionInfo,
    NominalType,
    RecursiveAliasInstanceType,
    TpyType,
    UnionType,
)

if TYPE_CHECKING:
    from .analyzer import SemanticAnalyzer


def compute_reached_symbols(
    module: TpyModule,
    analyzer: "SemanticAnalyzer",
    self_module: str,
    cycle_peers: frozenset[str] = frozenset(),
) -> set[str]:
    """Return defining modules this module's generated code references.

    Covers only non-builtin user modules other than `self_module`.
    `user_module_imports` are seeded unconditionally so existing import-driven
    inclusion semantics carry over; type-graph reaches add on top of that.
    `cycle_peers` are the modules of its import cycle.
    """
    registry = analyzer.registry
    reached: set[str] = set()

    def add_module(mod: str) -> None:
        if mod == self_module or not mod:
            return
        info = registry.get_module(mod)
        if info is not None and info.is_builtin:
            return
        reached.add(mod)

    def visit_type(t: object) -> None:
        if not isinstance(t, TpyType):
            return
        # A recursive alias's wrapper is a C++ type of its defining module.
        if isinstance(t, AliasRef):
            compiler = get_current_compiler()
            info = (compiler.wrapper_of_key.get((t.module, t.name))
                    if compiler is not None and t.module else None)
            if info is not None:
                add_module(info.origin)
            for arg in t.args:
                visit_type(arg)
            return
        if isinstance(t, RecursiveAliasInstanceType):
            add_module(t._origin())
            for arg in t.type_args:
                visit_type(arg)
            return
        if isinstance(t, UnionType):
            winfo = t.wrapper_info()
            if winfo is not None and winfo.origin:
                add_module(winfo.origin)
        if isinstance(t, NominalType):
            qname = t._module_qname
            if qname:
                add_module(module_from_qname(qname, registry))
            if t.type_args:
                for arg in t.type_args:
                    visit_type(arg)
            return
        for inner in t.inner_types():
            visit_type(inner)

    def visit_func_signature(f: TpyFunction) -> None:
        for _, ptype in f.params:
            visit_type(ptype)
        visit_type(f.return_type)
        if f.vararg_type is not None:
            visit_type(f.vararg_type)
        if f.kwarg_type is not None:
            visit_type(f.kwarg_type)
        for bound in f.type_param_bounds.values():
            visit_type(bound)
        if f.self_annotation is not None:
            visit_type(f.self_annotation)

    def visit_record(r: TpyRecord) -> None:
        for fld in r.fields:
            visit_type(fld.type)
        for base in r.bases:
            visit_type(base)
        for bound in r.type_param_bounds.values():
            visit_type(bound)
        for m in r.methods:
            visit_func_signature(m)
            visit_body(m.body)
        for nested in r.nested_records:
            visit_record(nested)

    def visit_protocol(p: TpyProtocol) -> None:
        for sig in p.methods:
            for _, ptype in sig.params:
                visit_type(ptype)
            visit_type(sig.return_type)
        for _, ftype in p.fields:
            visit_type(ftype)
        for parent in p.parent_protocols:
            visit_type(parent)

    def visit_stmt(s: TpyStmt) -> None:
        if isinstance(s, TpyVarDecl):
            visit_type(s.type)
        for child in _iter_typed_children(s):
            visit_type(child)

    def visit_body(stmts: list[TpyStmt] | None) -> None:
        if not stmts:
            return
        for s in stmts:
            visit_stmt(s)

    # Seed: every module the import statements bring in counts as reached,
    # whether or not the type walk also lands on it. Preserves the
    # backward-compatible "import => include" behavior; the type walk below
    # only adds more, never subtracts.
    # A module read off a package needs no import of the reader's own.
    for mod_name in (*module.user_module_imports, *analyzer.ctx.read_modules):
        add_module(mod_name)

    # Function re-export reach: when this module imports a function from
    # an intermediate that itself re-exports it from another module,
    # consumer codegen qualifies to the ultimate defining module
    # (`func_info.originating_module`) -- so that module must be in the
    # include set too. Critical for cycle re-exports where the
    # intermediate's `<peer>.hpp` suppresses the `using` line that
    # would otherwise route the call back through it.
    for src_mod, names in module.imports.items():
        src_info = registry.get_module(src_mod)
        if src_info is None:
            continue
        for original_name, _local in names:
            cell = (src_info.module_attributes or {}).get(original_name)
            finfos = src_info.functions.get(original_name)
            if finfos:
                ult = finfos[0].originating_module
            elif src_mod in cycle_peers and cell is not None:
                # A peer's forward header does not bring what it relays.
                ult = cell.binding.defining_module
            else:
                continue
            if ult and ult != src_mod:
                add_module(ult)

    for r in module.all_records():
        visit_record(r)
    for p in module.protocols:
        visit_protocol(p)
    for _name, entry in module.type_aliases.items():
        visit_type(entry[0])
    for f in module.functions:
        visit_func_signature(f)
        visit_body(f.body)
    visit_body(module.top_level_stmts)

    return reached


def _iter_typed_children(node) -> list[TpyType]:
    """Best-effort walk of TpyType-bearing fields on a statement or expression
    node. Reads dataclass fields whose values are TpyType instances or sequences
    of them; ignores everything else. Recurses into nested TpyStmt/TpyExpr
    children.

    Reach analysis only needs the types it can find; a missed body type is
    safe (it still falls under the function signature or record field path,
    or it lives in a builtin/local-only type).
    """
    out: list[TpyType] = []
    seen: set[int] = set()
    stack: list[object] = [node]
    while stack:
        cur = stack.pop()
        cid = id(cur)
        if cid in seen:
            continue
        seen.add(cid)
        if isinstance(cur, TpyType):
            out.append(cur)
            continue
        # What the program refers to and does not hold: a module's resolver
        # leads to the whole program.
        if isinstance(cur, Shared):
            continue
        d = getattr(cur, "__dict__", None)
        if not d:
            continue
        for k, v in d.items():
            # A callee's def (its declaration, body, the def a variant was
            # registered from) must not make callers include callee-body
            # types: the call reaches its signature, not its body.
            if isinstance(cur, FunctionInfo) and isinstance(v, TpyFunction):
                continue
            # `enum_member_of` records WHICH enum a `E.A` access resolved
            # through (a binding fact for codegen), not a type the module
            # reaches on its own: surfacing it here would re-add the
            # defining module's include past the aliased-re-export dedupe
            # (the access reaches the enum through the import edge already).
            if k == "enum_member_of":
                continue
            # The owning-slot copy obligations a generic body recorded name
            # the types of the SLOTS it copies into, which the diagnostic
            # discharge reads -- the module's generated code does not
            # reference them, so surfacing them here would add includes for
            # whatever a callee's body happens to store.
            if k in ("own_copy_obligations", "own_copy_forwards"):
                continue
            # A call's binding (`CallBinding`) names the record declaring
            # the callee, which the call reaches through its receiver's
            # type, never by name.
            if k == "call_binding":
                continue
            if v is None or isinstance(v, (str, int, float, bool, bytes)):
                continue
            if isinstance(v, TpyType):
                out.append(v)
            elif isinstance(v, (list, tuple, set, frozenset)):
                for item in v:
                    if isinstance(item, TpyType):
                        out.append(item)
                    elif hasattr(item, "__dict__"):
                        stack.append(item)
            elif hasattr(v, "__dict__"):
                stack.append(v)
    return out
