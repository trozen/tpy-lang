"""Lowering of a flat tuple-literal assignment `a, b = (e0, e1)` into
per-element single-assigns, over the bodies as the last eager macro left
them.

A reference element of a value-tuple unpack would be COPIED, not aliased --
a silent divergence from CPython (which aliases). Single-assigns reuse the
borrow/const/move machinery that aliases reference elements correctly.

Two lowerings. When every element is a bare name or a literal and no target
is read by the RHS, bind directly (`a = e0; b = e1`): such elements cannot
raise or suspend and nothing reads a target, so left-to-right binding
matches Python -- and a single-assign of a reference name still aliases.
Otherwise (a swap `a, b = (b, a)`, or an element that can raise / await /
yield mid-unpack) evaluate every element into a hidden temp FIRST, then bind
the targets: "evaluate the whole RHS before binding any target" holds, and a
swap needs no special case. `_` targets are evaluated for side effects and
dropped.

The decision is taken here, after expansion, and not in the parser: a
function macro may rewrite an element into a read of a target, and a
macro-built `ast.tuple_unpack` takes the same lowering as a written one.
An arity-mismatched RHS keeps the `TpyTupleUnpack`, so sema reports it.
"""

from ..identity_map import IdentityMap, IdentitySet
from ..parse.nodes import (
    SynthName, TpyBoolLiteral, TpyBytesLiteral, TpyExprStmt, TpyFloatLiteral,
    TpyFunction, TpyIntLiteral, TpyModule, TpyName, TpyNoneLiteral, TpyStmt,
    TpyExpr, TpyStrLiteral, TpyTupleUnpack, TpyVarDecl, read_names,
)

# Exactly the nodes an `ast.Name` / `ast.Constant` element parses to: none of
# them can raise or suspend.
_SIMPLE_ELEMENTS = (TpyName, TpyBoolLiteral, TpyIntLiteral, TpyFloatLiteral,
                    TpyStrLiteral, TpyBytesLiteral, TpyNoneLiteral)


def _needs_temps(stmt: TpyTupleUnpack) -> bool:
    elts = stmt.literal_elements()
    assert elts is not None
    if not all(isinstance(e, _SIMPLE_ELEMENTS) for e in elts):
        return True
    targets = {t for t in stmt.targets if t is not None}
    return any(read_names(e) & targets for e in elts)


def _collect(stmts: list[TpyStmt], body_id: int,
             out: list[tuple[int, TpyTupleUnpack]],
             seen: IdentitySet[TpyTupleUnpack]) -> None:
    for stmt in stmts:
        if (isinstance(stmt, TpyTupleUnpack)
                and stmt.literal_elements() is not None):
            if stmt not in seen:
                seen.add(stmt)
                out.append((body_id, stmt))
        for body in stmt.sub_bodies():
            if body:
                _collect(body, body_id, out, seen)


def _rewrite(stmts: list[TpyStmt],
             numbers: IdentityMap[TpyTupleUnpack, int]) -> None:
    out: list[TpyStmt] = []
    changed = False
    for stmt in stmts:
        for body in stmt.sub_bodies():
            if body:
                _rewrite(body, numbers)
        elts = (stmt.literal_elements()
                if isinstance(stmt, TpyTupleUnpack) else None)
        if elts is not None:
            assert isinstance(stmt, TpyTupleUnpack)
            out.extend(_lower(stmt, elts, numbers.get(stmt)))
            changed = True
        elif isinstance(stmt, TpyTupleUnpack) and stmt.declared_types:
            # A later macro replaced the literal the type was given on: the
            # target is declared ahead of the unpack, as `x: T` written; a
            # target it removed has no binding left to type.
            declared = dict(stmt.declared_types)
            out.extend(TpyVarDecl(target, declared.pop(target), None,
                                  loc=stmt.loc)
                       for target in stmt.targets
                       if target is not None and target in declared)
            stmt.declared_types = {}
            out.append(stmt)
            changed = True
        else:
            out.append(stmt)
    if changed:
        stmts[:] = out


def _lower(stmt: TpyTupleUnpack, elts: list[TpyExpr],
           n: int | None) -> list[TpyStmt]:
    loc = stmt.loc
    # A target named twice takes its type at its first binding.
    declared = dict(stmt.declared_types)
    # Every statement keeps the unpack's loc so sema records each target's
    # declared type and diagnostics point at the source line.
    if n is None:
        result: list[TpyStmt] = []
        for target, elt in zip(stmt.targets, elts):
            if target is None:
                result.append(TpyExprStmt(elt, loc=loc))
            else:
                result.append(TpyVarDecl(target, declared.pop(target, None),
                                         elt, loc=loc))
        return result
    evals: list[TpyStmt] = []
    binds: list[TpyStmt] = []
    for i, (target, elt) in enumerate(zip(stmt.targets, elts)):
        if target is None:
            evals.append(TpyExprStmt(elt, loc=loc))
            continue
        temp = SynthName(f"__unpack_{n}_{i}")
        # The temp is live only between eval and bind; keep it a local of
        # the enclosing body (incl. module __tpy_init), never a global.
        # `stands_for` is display text, no lexical field: a macro's
        # generated target (a `Tok`) goes in as its plain spelling.
        evals.append(TpyVarDecl(temp, None, elt, loc=loc,
                                module_init_local=True,
                                stands_for=str(target)))
        binds.append(TpyVarDecl(target, declared.pop(target, None),
                                TpyName(temp, loc=loc), loc=loc,
                                unpack_target=True))
    return evals + binds


def desugar_tuple_literal_unpacks(module: TpyModule,
                                  defs: list[TpyFunction]) -> None:
    """Lower every tuple-literal unpack in the module's top level and in
    `defs` (each definition once; nested defs are listed of their own).

    Temps are numbered over the temp-producing unpacks only, in source
    order (the parser's sequence stamp); an unpack without a stamp (a
    quoted fragment or a macro-built one) is numbered after them, in walk
    order, so two separately installed fragments never share a name. Two
    copies of one written unpack share its number when they sit in distinct
    bodies (a method expansion's clones); a second copy in the same body (a
    function macro duplicating it) is numbered as an unstamped one."""
    found: list[tuple[int, TpyTupleUnpack]] = []
    seen: IdentitySet[TpyTupleUnpack] = IdentitySet()
    bodies: list[list[TpyStmt]] = []
    if module.top_level_stmts:
        bodies.append(module.top_level_stmts)
    for func in defs:
        if func.body:
            bodies.append(func.body)
    for body_id, body in enumerate(bodies):
        _collect(body, body_id, found, seen)
    temp_form = [(b, u) for b, u in found if _needs_temps(u)]
    stamped = sorted({u.parse_seq for _, u in temp_form
                      if u.parse_seq is not None})
    by_seq = {seq: i for i, seq in enumerate(stamped)}
    numbers: IdentityMap[TpyTupleUnpack, int] = IdentityMap()
    used: set[tuple[int, int]] = set()
    next_n = len(stamped)
    for body_id, u in temp_form:
        if u.parse_seq is not None and (body_id, u.parse_seq) not in used:
            used.add((body_id, u.parse_seq))
            numbers[u] = by_seq[u.parse_seq]
        else:
            numbers[u] = next_n
            next_n += 1
    for body in bodies:
        _rewrite(body, numbers)
