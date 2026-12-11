"""The import-cycle settle of `A | None` read before A's recursion was known.

A cycle member compiled before its peer reads the peer's union alias A
before the peer registers its classes, so before A's recursion through them
is decided: `A | None` resolves to the flattened union, marked with A's
declaration (`UnionType.alias_none_of`). Once every member is finalized,
each such union whose A turned out recursive is rewritten to what an
importer reading the settled alias writes, `OptionalType` of A's union --
in the module's annotations and in every declaration fact built from them.
A union that never spelled A carries no mark and keeps its form.
"""
from __future__ import annotations

from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING, Any

from ..compilation_context import get_current_compiler
from ..typesys import OptionalType, TpyType, UnionType, alias_optional

if TYPE_CHECKING:
    from .analyzer import SemanticAnalyzer
    from ..parse.nodes import TpyModule


def _settled(typ: TpyType, own_module: str) -> TpyType:
    if isinstance(typ, UnionType):
        decl = typ.alias_none_of
        if decl is not None and isinstance(decl.body, UnionType):
            # The rule the resolver applies, now the recursion is known.
            settled = alias_optional(dc_replace(decl.body, denotes=decl), own_module)
            if isinstance(settled, OptionalType):
                return settled
    return typ.map_inner_types(lambda t: _settled(t, own_module))


def settle_alias_optionals(analyzer: 'SemanticAnalyzer', module: 'TpyModule',
                           own_module: str) -> None:
    """Rewrite `module`'s flattened `A | None` over a peer's alias A that
    is now known recursive, in its annotations, its functions' and records'
    registered facts, its globals and its own alias bodies."""
    def fix(t: Any) -> Any:
        return _settled(t, own_module) if isinstance(t, TpyType) else t

    def fix_func(func: Any) -> None:
        for i, (pname, typ) in enumerate(func.params):
            fixed = fix(typ)
            if fixed is not typ:
                func.params[i] = (pname, fixed)
        for attr in ("return_type", "vararg_type", "kwarg_type"):
            old = getattr(func, attr, None)
            if old is not None:
                new = fix(old)
                if new is not old:
                    setattr(func, attr, new)

    def fix_info(fi: Any) -> None:
        for p in fi.params:
            p.type = fix(p.type)
        if fi.return_type is not None:
            fi.return_type = fix(fi.return_type)
        if getattr(fi, "async_inner_return", None) is not None:
            fi.async_inner_return = fix(fi.async_inner_return)

    registry = analyzer.ctx.registry
    seen: set[int] = set()
    for func in module.functions:
        fix_func(func)
        for fi in registry.get_function(func.name) or ():
            if id(fi) not in seen:
                seen.add(id(fi))
                fix_info(fi)
    for record in module.all_records():
        for f in record.fields:
            f.type = fix(f.type)
        for method in record.methods:
            fix_func(method)
        info = registry.get_record(record.name)
        if info is None:
            continue
        for f in info.fields:
            f.type = fix(f.type)
        for overloads in info.methods.values():
            for fi in overloads:
                if id(fi) not in seen:
                    seen.add(id(fi))
                    fix_info(fi)
        for prop in info.properties.values():
            for fi in getattr(prop, "accessors", ()):
                if id(fi) not in seen:
                    seen.add(id(fi))
                    fix_info(fi)
    for stmt in module.top_level_stmts or ():
        old = getattr(stmt, "type", None)
        if isinstance(old, TpyType):
            new = fix(old)
            if new is not old:
                stmt.type = new
    analyzer.registrar.map_queued_default_slots(fix)
    exports = analyzer.ctx.module_decl_exports
    if exports is not None:
        for name, typ in list(exports.variables.items()):
            exports.variables[name] = fix(typ)
    compiler = get_current_compiler()
    for name, (typ, loc, tps, kinds) in list(module.type_aliases.items()):
        fixed = fix(typ)
        if fixed is typ:
            continue
        module.type_aliases[name] = (fixed, loc, tps, kinds)
        decl = (compiler.own_alias_decl(own_module, name)
                if compiler is not None else None)
        if decl is not None:
            decl.body = fixed
