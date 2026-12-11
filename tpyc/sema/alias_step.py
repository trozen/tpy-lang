"""The component alias step: every `type` alias of an import component is
published before any body is resolved, the bodies resolve in one order
across the component, and the recursion fact is settled per strongly
connected group of aliases, over the resolved bodies.

A reference to an alias whose body is still pending resolves to an
`AliasRef` carrying the declaration (`TypeResolver._alias_use`). Within one
group every reference to a member is pending, whatever the order, so the
verdicts below never depend on which member resolved first.
"""
from __future__ import annotations

import dataclasses
import heapq
from typing import Any, Callable, Iterable

from ..compilation_context import get_current_compiler
from ..diagnostics import SemanticError
from ..facts import provides
from ..scc import strongly_connected_components
from ..typesys import (
    AliasRef, RecursiveUnionInfo, TpyType, TypeAliasInfo, TypeParamRef, UnionType,
    PENDING_ALIAS_BODY, MarkerAssertionError, is_void_like_type, make_send_marker, make_sync_marker,
    make_union, substitute_type_params_structural, types_held_by_value, unwrap_ref_type,
)
from ..parse.imports import EvalKind
from ..symbol_binding import SymbolKind, install_binding
from ..parse.nodes import ParseError
from ..parse.resolve_refs import _alias_ref_names, _resolve_value_position



class AliasStepError(Exception):
    """A refusal located in a member of the component, which the driver
    reports against that module."""
    def __init__(self, message: str, compiled: Any, lineno: int | None) -> None:
        super().__init__(message)
        self.message = message
        self.compiled = compiled
        self.lineno = lineno


Key = tuple[str, str]  # (defining module, alias name)


def _refs_in(typ: TpyType, members: set[int]) -> list[AliasRef]:
    """The pending references to a member of `members` in `typ`."""
    out: list[AliasRef] = []

    def walk(t: TpyType) -> None:
        if isinstance(t, AliasRef) and t.decl is not None and id(t.decl) in members:
            out.append(t)
        for inner in t.inner_types():
            if isinstance(inner, TpyType):
                walk(inner)
    walk(typ)
    return out


def _expand(ref: AliasRef, body: TpyType) -> TpyType:
    """`ref`'s target body with its type arguments substituted."""
    decl = ref.decl
    assert decl is not None
    if not decl.type_params:
        return body
    subst = {tp: a for tp, a in zip(decl.type_params, ref.args) if isinstance(a, TpyType)}
    return substitute_type_params_structural(body, subst)


def _replace_refs(typ: TpyType,
                  pick: 'Callable[[AliasRef], TpyType | None]') -> TpyType:
    """`typ` with each `AliasRef` `pick` answers replaced by its answer."""
    if isinstance(typ, AliasRef):
        new = pick(typ)
        if new is not None:
            return new
    return typ.map_inner_types(lambda t: _replace_refs(t, pick))


def _retained_formals(by_id: dict, ids: set[int], raw: dict[int, TpyType]) -> dict[int, set[str]]:
    """Each member's type parameters its body keeps: the least fixpoint
    over references to members, where an argument counts only at a formal
    the target keeps (`type F[T] = Drop[A]` keeps no T, and neither does
    `type G[T] = F[T]`)."""
    retained: dict[int, set[str]] = {i: set() for i in by_id}

    def occ(t: TpyType, out: set[str]) -> None:
        if isinstance(t, TypeParamRef):
            out.add(t.name)
            return
        if isinstance(t, AliasRef) and t.decl is not None and id(t.decl) in ids:
            j = id(t.decl)
            tps = by_id[j].type_params
            for k, a in enumerate(t.args):
                if isinstance(a, TpyType) and (k >= len(tps) or tps[k] in retained[j]):
                    occ(a, out)
            return
        for inner_t in t.inner_types():
            if isinstance(inner_t, TpyType):
                occ(inner_t, out)
    changed = True
    while changed:
        changed = False
        for i in by_id:
            out: set[str] = set()
            occ(raw[i], out)
            out &= set(by_id[i].type_params)
            if out != retained[i]:
                retained[i] = out
                changed = True
    return retained


def _and_list(items: list[str]) -> str:
    """`'A' and 'B'`, `'A', 'B' and 'C'`."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _top_members(body: TpyType) -> list[TpyType]:
    return list(body.members) if isinstance(body, UnionType) else [body]


def settle_group(group: list[TypeAliasInfo], raw: dict[int, TpyType]) -> dict[int, TpyType]:
    """The final bodies of one group of aliases resolved together, and each
    member's `is_recursive`, from their raw bodies (references to members
    pending). Order-free: it reads only the reference graph.

    1. A union's top-level item naming a member is spliced in:
       `A = int32 | B` takes B's items.
    2. A member on a cycle of the remaining references whose written body
       is a union is an anchor: it gets a wrapper and stays a reference
       inside the anchors. Every other member is transparent (inlined); a
       cycle through transparent members only has no wrapper to break it.
    3. Outside the anchors, a non-generic anchor reads as its use-site
       form, its body, as it does from outside the group.
    """
    ids = {id(d) for d in group}
    by_id = {id(d): d for d in group}
    order = {id(d): k for k, d in enumerate(group)}

    def member_ref(t: TpyType) -> AliasRef | None:
        if isinstance(t, AliasRef) and t.decl is not None and id(t.decl) in ids:
            return t
        return None

    # 1. Splice a union's top-level member items (a member's items are its
    # union's items, a bare alias's are its target's, any other body is one).
    def items(i: int, seen: frozenset[int]) -> list[TpyType]:
        out: list[TpyType] = []
        for m in _top_members(raw[i]):
            r = member_ref(m)
            if r is None:
                out.append(m)
                continue
            j = id(r.decl)
            if j in seen:
                raise SemanticError(
                    f"direct recursion in type alias '{by_id[i].decl_name}' -- every "
                    f"recursive path must go through an indirecting container "
                    f"(list, dict, set, Optional, Ptr, or a record providing "
                    f"pointer indirection)", by_id[i].loc)
            sub = items(j, seen | {j})
            out.extend(_top_members(_expand(r, sub[0] if len(sub) == 1 else make_union(*sub))))
        return out
    bodies: dict[int, TpyType] = {}
    for d in group:
        i = id(d)
        if isinstance(raw[i], UnionType):
            its = items(i, frozenset({i}))
            if its == list(raw[i].members):
                # Nothing spliced: keep the union as written (an anchor's
                # body read through `type C = B` keeps B's anchor).
                bodies[i] = raw[i]
            else:
                bodies[i] = its[0] if len(its) == 1 else make_union(*its)
        else:
            bodies[i] = raw[i]

    # 2. Cycles over the remaining references; anchors. A reference's
    # argument is followed only where the target's body keeps that formal
    # (`type F[T] = Drop[A]` over `type Drop[T] = int32` names no A).
    used = _retained_formals(by_id, ids, raw)

    def refs(t: TpyType, out: set[int]) -> None:
        if isinstance(t, AliasRef) and t.decl is not None and id(t.decl) in ids:
            j = id(t.decl)
            out.add(j)
            tps = by_id[j].type_params
            for k, a in enumerate(t.args):
                if isinstance(a, TpyType) and (k >= len(tps) or tps[k] in used[j]):
                    refs(a, out)
            return
        for inner_t in t.inner_types():
            if isinstance(inner_t, TpyType):
                refs(inner_t, out)

    def edge_set(i: int) -> list[int]:
        out: set[int] = set()
        refs(bodies[i], out)
        return sorted(out, key=order.__getitem__)
    edges = {i: edge_set(i) for i in bodies}
    cyclic: set[int] = set()
    for comp in strongly_connected_components(list(edges), lambda i: edges[i]):
        if len(comp) > 1 or comp[0] in edges[comp[0]]:
            cyclic.update(comp)
    # An anchor is a union alias that reaches itself without passing
    # through another union alias, read off the graph so the verdict does
    # not depend on which member resolved first.
    def reaches_itself(i: int) -> bool:
        seen: set[int] = set()
        stack = list(edges[i])
        while stack:
            j = stack.pop()
            if j == i:
                return True
            if j in seen or isinstance(raw[j], UnionType):
                continue
            seen.add(j)
            stack.extend(edges[j])
        return False
    anchors = {i for i in cyclic if isinstance(raw[i], UnionType) and reaches_itself(i)}
    rest = {i: [j for j in edges[i] if j not in anchors] for i in edges if i not in anchors}
    for comp in strongly_connected_components(list(rest), lambda i: rest[i]):
        if len(comp) > 1 or comp[0] in rest[comp[0]]:
            first = min(comp, key=order.__getitem__)
            name = by_id[first].decl_name
            if any(isinstance(raw[j], UnionType) for j in comp):
                names = _and_list([f"'{by_id[j].decl_name}'"
                                   for j in sorted(comp, key=order.__getitem__)])
                raise SemanticError(
                    f"type aliases {names} refer to each other but neither "
                    f"refers to itself; mutual recursion of this shape is not "
                    f"supported yet", by_id[first].loc)
            raise ParseError(
                f"Recursive type alias '{name}' must use a "
                f"union form (e.g. `type {name} = SomeBaseType "
                f"| list[{name}]`). Bare non-union self-recursion "
                f"(`type {name} = list[{name}]`) is not "
                f"supported.",
                loc=by_id[first].loc,
            )
    # 3. Inline the transparent members (acyclic): `inner` keeps anchors as
    # references, `final` reads a non-generic anchor outside the anchors as
    # its body.
    inner_memo: dict[int, TpyType] = {}

    def inner(i: int) -> TpyType:
        if i not in inner_memo:
            inner_memo[i] = _replace_refs(
                bodies[i],
                lambda r: (None if id(r.decl) not in ids or id(r.decl) in anchors
                           else _expand(r, inner(id(r.decl)))))
        return inner_memo[i]

    _check_mutual_boundary(by_id, edges, anchors, order, inner)

    # A non-generic anchor's settled body carries its identity, (defining
    # module, name), wherever it is read: as the alias and inlined into a
    # transparent member (`type JsonObj = dict[str, Json]`).
    keyed: dict[int, TpyType] = {}
    for i in anchors:
        body = inner(i)
        if not by_id[i].type_params and isinstance(body, UnionType):
            body = dataclasses.replace(body, wrapper_key=(by_id[i].decl_module, by_id[i].decl_name))
        keyed[i] = body
    final: dict[int, TpyType] = {}
    for i in bodies:
        if i in anchors:
            final[i] = keyed[i]
        else:
            final[i] = _replace_refs(
                inner(i),
                lambda r: (keyed[id(r.decl)]
                           if id(r.decl) in anchors and not r.decl.type_params
                           else None))
    for i, d in by_id.items():
        d.is_recursive = i in anchors
    return final


def _held_anchors(t: TpyType, anchors: set[int], out: set[int]) -> None:
    """The anchors `t`'s storage form holds by value (not behind a
    heap-storing container or a pointer), into `out`."""
    for held in types_held_by_value(t, stop_at_indirecting=True):
        if isinstance(held, AliasRef) and held.decl is not None and id(held.decl) in anchors:
            out.add(id(held.decl))


def _check_mutual_boundary(by_id: 'dict[int, TypeAliasInfo]',
                           edges: 'dict[int, list[int]]', anchors: 'set[int]',
                           order: 'dict[int, int]',
                           inner: 'Callable[[int], TpyType]') -> None:
    """The mutual-alias shapes the wrapper layout and emission build:
    anchors referring to each other are declared in one module, and an
    anchor holds another by value only when that one's wrapper is complete
    before it -- wrappers are defined in name order -- and no anchors hold
    each other by value in a cycle. Every other shape is refused here,
    located, rather than reaching the C++ build."""
    def names(ids: 'Iterable[int]') -> str:
        return _and_list([f"'{by_id[j].decl_name}'"
                          for j in sorted(ids, key=order.__getitem__)])

    sub = {i: sorted({id(r.decl) for r in _refs_in(inner(i), anchors)}, key=order.__getitem__)
           for i in anchors}
    for comp in strongly_connected_components(sorted(anchors, key=order.__getitem__),
                                              lambda i: sub[i]):
        if len(comp) < 2:
            continue
        first = by_id[min(comp, key=order.__getitem__)]
        generic = [j for j in comp if by_id[j].type_params]
        if generic:
            g = by_id[min(generic, key=order.__getitem__)]
            others = ", ".join(by_id[j].decl_name for j in sorted(comp, key=order.__getitem__)
                               if by_id[j] is not g)
            raise SemanticError(
                f"alias '{g.decl_name}' participates in a type cycle (through "
                f"{others}); mutual recursion across generic aliases is not "
                f"supported", g.loc)
        if len({by_id[j].decl_module for j in comp}) > 1:
            raise SemanticError(
                f"type aliases {names(comp)} refer to each other across an "
                f"import cycle; mutual recursion across modules is not "
                f"supported yet", first.loc)
    held: dict[int, list[int]] = {}
    for i in sorted(anchors, key=order.__getitem__):
        out: set[int] = set()
        body = inner(i)
        for m in (body.members if isinstance(body, UnionType) else (body,)):
            _held_anchors(unwrap_ref_type(m), anchors, out)
        out.discard(i)
        held[i] = sorted((j for j in out if by_id[j].decl_module == by_id[i].decl_module),
                         key=order.__getitem__)

    def refuse(i: int, j: int) -> SemanticError:
        return SemanticError(
            f"type alias '{by_id[i].decl_name}' holds '{by_id[j].decl_name}' by "
            f"value; recursive aliases referring to each other must "
            f"do so through a container (list, dict) or Ptr",
            by_id[i].loc)
    for comp in strongly_connected_components(sorted(anchors, key=order.__getitem__),
                                              lambda i: held[i]):
        if len(comp) > 1:
            i = min(comp, key=order.__getitem__)
            raise refuse(i, next(j for j in held[i] if j in comp))
    for i in sorted(anchors, key=order.__getitem__):
        for j in held[i]:
            if not by_id[j].decl_name < by_id[i].decl_name:
                raise refuse(i, j)


@provides(TypeAliasInfo.decl_module, TypeAliasInfo.decl_name, TypeAliasInfo.is_type_statement)
def publish_aliases(compiler: Any, members: 'list[Any]') -> None:
    """Publish every alias declaration of `members` before any module of
    their layer binds its imports: its `TypeAliasInfo`, body pending, in
    the module's TYPE_ALIAS attribute cell (which re-exports copy) and its
    exports."""
    for compiled in members:
        module = compiled.ast
        resolver = module.resolver if module is not None else None
        if resolver is None:
            continue
        resolver.attach_module_tables(compiler, compiled.name)
        resolver.local_alias_names = frozenset(module.type_aliases)
        # The defining module as sema names it: unique per module, where
        # the public name folds private submodules together (`pkg._a`,
        # `pkg._b` -> `pkg`).
        defining = "__main__" if compiled.is_entry_point else compiled.name
        for name, entry in module.type_aliases.items():
            _ref, loc, tps, kinds = entry
            info = TypeAliasInfo(body=PENDING_ALIAS_BODY, type_params=list(tps),
                                 type_param_kinds=list(kinds), loc=loc)
            TypeAliasInfo.is_type_statement.publish(
                info, module.alias_eval_kinds.get(name) is not EvalKind.EAGER)
            TypeAliasInfo.decl_module.publish(info, defining)
            TypeAliasInfo.decl_name.publish(info, name)
            install_binding(compiled.module_attributes, name, SymbolKind.TYPE_ALIAS, info)
            compiled.exports.type_aliases[name] = info


def resolve_component_aliases(compiler: Any, members: 'list[Any]') -> None:
    """Resolve and settle the bodies of every alias `members` (one import
    component, in compile order) published, writing each declaration's
    body and `is_recursive` in place."""
    decls: list[tuple[TypeAliasInfo, Any, int]] = []
    for compiled in members:
        module = compiled.ast
        if module is None or module.resolver is None:
            continue
        for pos, name in enumerate(module.type_aliases):
            info = compiled.exports.type_aliases.get(name)
            if info is not None:
                decls.append((info, compiled, pos))
    if not decls:
        return
    rank = {id(d): i for i, (d, _c, _p) in enumerate(decls)}
    where = {id(d): (c, p) for d, c, p in decls}

    def deps(i: int) -> list[int]:
        d = decls[i][0]
        compiled, pos = where[id(d)]
        module = compiled.ast
        ref = module.type_aliases[d.decl_name][0]
        eager = not d.is_type_statement
        out: set[int] = set()
        for spelled in _alias_ref_names(ref) - set(d.type_params):
            # What the body's spelling binds, as the resolver reads it.
            target = module.resolver.bound_alias_of(spelled)
            if target is None or id(target) not in rank or target is d:
                continue
            # An assignment alias reads only the aliases declared before it.
            if eager and where[id(target)][0] is compiled and where[id(target)][1] > pos:
                continue
            out.add(rank[id(target)])
        return sorted(out)

    memo: dict[int, list[int]] = {}

    def deps_once(i: int) -> list[int]:
        if i not in memo:
            memo[i] = deps(i)
        return memo[i]

    # Condense the cycles; take the ready group with the earliest member
    # (compile order, then declaration order) breaks ties.
    nodes = list(range(len(decls)))
    groups = [sorted(c) for c in strongly_connected_components(nodes, deps_once)]
    owner = {n: gi for gi, g in enumerate(groups) for n in g}
    waiting = [0] * len(groups)
    dependents: list[list[int]] = [[] for _ in groups]
    for gi, g in enumerate(groups):
        for dg in {owner[d] for n in g for d in deps_once(n)} - {gi}:
            waiting[gi] += 1
            dependents[dg].append(gi)
    ready = [(g[0], gi) for gi, g in enumerate(groups) if not waiting[gi]]
    heapq.heapify(ready)
    while ready:
        _, gi = heapq.heappop(ready)
        group = [decls[n] for n in groups[gi]]
        _resolve_group(group, compiler.deferred_alias_markers)
        for gj in dependents[gi]:
            waiting[gj] -= 1
            if not waiting[gj]:
                heapq.heappush(ready, (groups[gj][0], gj))
    for compiled in members:
        module = compiled.ast
        if module.resolver is not None and module.type_aliases:
            # Each body is its declaration's, read once every group settled
            # (a later group reads the written refs of an earlier module).
            module.type_aliases = {
                n: (compiled.exports.type_aliases[n].body, loc, tps, kinds)
                for n, (_ref, loc, tps, kinds) in module.type_aliases.items()}


def _resolve_group(group: 'list[tuple[TypeAliasInfo, Any, int]]',
                   deferred: list) -> None:
    raw: dict[int, TpyType] = {}
    for info, compiled, pos in group:
        module = compiled.ast
        resolver = module.resolver
        ref = module.type_aliases[info.decl_name][0]
        scope = dict(zip(info.type_params, info.type_param_kinds)) if info.type_params else None
        names = list(module.type_aliases)
        later = (frozenset(names[pos + 1:])
                 if not info.is_type_statement
                 else frozenset())
        markers: list = []
        try:
            with (resolver.hole_position("a type alias"), resolver.hiding_aliases(later),
                  resolver.deferring_markers(markers)):
                raw[id(info)] = _resolve_value_position(resolver, ref, scope)
        except (ParseError, SemanticError) as e:
            raise _located(e, group, (info, compiled)) from None
        deferred.extend((inner, trait, loc, compiled) for inner, trait, loc in markers)
    try:
        final = settle_group([g[0] for g in group], raw)
    except (ParseError, SemanticError) as e:
        raise _located(e, group, None) from None
    for info, compiled, _pos in group:
        module = compiled.ast
        body = final[id(info)]
        info.body = body
        if info.is_recursive:
            module.recursive_union_names.add(info.decl_name)
            if not info.type_params and isinstance(body, UnionType):
                _register_wrapper(info, body, compiled.name)


def _located(e: 'ParseError | SemanticError',
             group: 'list[tuple[TypeAliasInfo, Any, int]]',
             current: 'tuple[TypeAliasInfo, Any] | None') -> AliasStepError:
    """An alias-step error at its module: the alias whose declaration the
    error's location IS, else the module whose body was being resolved,
    else the group's first alias."""
    loc = e.loc
    for info, compiled, _pos in group:
        if loc is not None and info.loc is loc:
            return AliasStepError(e.message, compiled, loc.line)
    line = loc.line if loc is not None else getattr(e, "lineno", None)
    info, compiled = current if current is not None else group[0][:2]
    if line is None and info.loc is not None:
        line = info.loc.line
    return AliasStepError(e.message, compiled, line)


def check_deferred_markers(checks: list) -> None:
    """Ask the Send / Sync assertions the component's alias bodies made
    (`TypeResolver.deferring_markers`) once every record they can reach is
    solved: the bodies resolve before any member's `types` seal, so their
    answer is the same whichever member compiles first."""
    for written, trait, loc, compiled in checks:
        inner = _replace_refs(
            written, lambda r: (_expand(r, r.decl.body)
                                if r.decl is not None and r.decl.body is not PENDING_ALIAS_BODY
                                else None))
        try:
            if trait == "Send":
                make_send_marker(inner)
            else:
                make_sync_marker(inner)
        except MarkerAssertionError as e:
            message = str(e)
            if e.trait_failed:
                # The trait failed on a member: name the type the marker was
                # written over. Other refusals (`Fn`) keep their own text.
                message = f"`{trait}[{written}]`: '{written}' is not {trait}"
            raise AliasStepError(message, compiled,
                                 loc.line if loc is not None else None) from None


@provides(RecursiveUnionInfo.anchor_key)
def _register_wrapper(info: TypeAliasInfo, body: UnionType, origin: str) -> None:
    """Index an anchor's wrapper when its group settles, before any member
    registers a signature that spells it."""
    compiler = get_current_compiler()
    if compiler is None:
        return
    key = (info.decl_module, info.decl_name)
    entry = RecursiveUnionInfo(name=info.decl_name, full_members=body.members, origin=origin)
    RecursiveUnionInfo.anchor_key.publish(entry, key)
    compiler.wrapper_of_key[key] = entry
    compiler.union_wrapper_index.setdefault(body.members, entry)
    non_none = tuple(m for m in body.members if not is_void_like_type(m))
    if len(non_none) < len(body.members):
        compiler.union_wrapper_index.setdefault(non_none, entry)
